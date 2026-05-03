"""
Módulo de tracking VICAR — WashLogicTracker.

Mantiene el estado de cada vehículo detectado:
  - Cuánto tiempo lleva presente en escena
  - Si ya fue contabilizado como lavado completo
  - Tolerancia ante desapariciones momentáneas (oclusión, parpadeo)

Estado por vehículo (vehicle_id → dict):
  {
    'first_seen'    : float (timestamp),
    'last_seen'     : float (timestamp),
    'disappeared'   : int  (frames sin detección),
    'counted'       : bool (ya se registró como lavado),
    'db_registered' : bool (ya se guardó en DB),
    'bbox'          : [x1,y1,x2,y2] último bbox conocido,
  }
"""

import time
import logging
from typing import Optional

logger = logging.getLogger(__name__)


class WashLogicTracker:
    """
    Tracker simple basado en IoU para asociar detecciones entre frames.

    En edge se prefiere un algoritmo ligero (IoU + distancia centroide)
    sobre soluciones pesadas como DeepSORT que requieren re-identificación
    con red neuronal adicional.
    """

    def __init__(self,
                 min_wash_time_seconds: int = 120,
                 max_disappeared_frames: int = 30) -> None:
        self.min_wash_time   = min_wash_time_seconds
        self.max_disappeared = max_disappeared_frames

        self.tracked_vehicles: dict[int, dict] = {}
        self._next_id = 0

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------

    def update(self, detections: list[dict]) -> dict[int, dict]:
        """
        Asocia las detecciones del frame actual con los vehículos trackeados.
        Retorna el estado actualizado de todos los vehículos activos.
        """
        now = time.time()

        if not detections:
            self._increment_disappeared()
            self._remove_lost_vehicles()
            return self.tracked_vehicles

        if not self.tracked_vehicles:
            # Primer frame con detecciones: registrar todos como nuevos
            for det in detections:
                self._register(det, now)
        else:
            self._associate_detections(detections, now)

        self._check_wash_completion(now)
        self._remove_lost_vehicles()
        return self.tracked_vehicles

    def get_serializable_state(self) -> dict:
        """Retorna el estado en formato serializable para persistencia."""
        return {str(k): v for k, v in self.tracked_vehicles.items()}

    def restore_state(self, state: dict) -> None:
        """Restaura el estado desde la persistencia (post-apagón)."""
        self.tracked_vehicles = {int(k): v for k, v in state.items()}
        if self.tracked_vehicles:
            self._next_id = max(self.tracked_vehicles.keys()) + 1
        logger.info(
            "Estado del tracker restaurado: %d vehículos activos",
            len(self.tracked_vehicles)
        )

    # ------------------------------------------------------------------
    # Métodos internos
    # ------------------------------------------------------------------

    def _register(self, detection: dict, now: float) -> int:
        vid = self._next_id
        self._next_id += 1
        self.tracked_vehicles[vid] = {
            'first_seen'    : now,
            'last_seen'     : now,
            'disappeared'   : 0,
            'counted'       : False,
            'db_registered' : False,
            'bbox'          : detection['bbox'],
        }
        logger.debug("Nuevo vehículo registrado: ID=%d", vid)
        return vid

    def _increment_disappeared(self) -> None:
        for vid in self.tracked_vehicles:
            self.tracked_vehicles[vid]['disappeared'] += 1

    def _remove_lost_vehicles(self) -> None:
        lost = [
            vid for vid, data in self.tracked_vehicles.items()
            if data['disappeared'] > self.max_disappeared
        ]
        for vid in lost:
            logger.debug("Vehículo perdido por desaparición: ID=%d", vid)
            del self.tracked_vehicles[vid]

    def _associate_detections(self, detections: list[dict], now: float) -> None:
        """
        Asociación greedy por distancia de centroide.
        Suficiente para zona de lavado de baja densidad vehicular.
        """
        unmatched_detections = list(range(len(detections)))
        matched_vids: set[int] = set()

        for vid, data in self.tracked_vehicles.items():
            if not unmatched_detections:
                break

            best_idx, best_dist = self._closest_detection(
                data['bbox'], detections, unmatched_detections
            )

            if best_dist < 150:   # umbral en píxeles (ajustar según resolución)
                self.tracked_vehicles[vid].update({
                    'last_seen'  : now,
                    'disappeared': 0,
                    'bbox'       : detections[best_idx]['bbox'],
                })
                unmatched_detections.remove(best_idx)
                matched_vids.add(vid)
            else:
                self.tracked_vehicles[vid]['disappeared'] += 1

        # Detecciones sin asociar → nuevos vehículos
        for idx in unmatched_detections:
            self._register(detections[idx], now)

    @staticmethod
    def _closest_detection(bbox: list, detections: list[dict],
                            candidates: list[int]) -> tuple[int, float]:
        """Retorna el índice y distancia del centroide más cercano."""
        import math
        cx = (bbox[0] + bbox[2]) / 2
        cy = (bbox[1] + bbox[3]) / 2

        best_idx  = candidates[0]
        best_dist = float('inf')

        for idx in candidates:
            det = detections[idx]['bbox']
            dx  = (det[0] + det[2]) / 2 - cx
            dy  = (det[1] + det[3]) / 2 - cy
            dist = math.hypot(dx, dy)
            if dist < best_dist:
                best_dist = dist
                best_idx  = idx

        return best_idx, best_dist

    def _check_wash_completion(self, now: float) -> None:
        """Marca como 'counted' vehículos que superaron el tiempo mínimo de lavado."""
        for data in self.tracked_vehicles.values():
            if not data['counted']:
                elapsed = data['last_seen'] - data['first_seen']
                if elapsed >= self.min_wash_time:
                    data['counted'] = True
                    logger.info(
                        "Lavado completo. Tiempo en escena: %.1fs", elapsed
                    )