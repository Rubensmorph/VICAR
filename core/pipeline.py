"""
Pipeline VICAR — orquestador del ciclo de IA.

Responsabilidades:
  - Coordinar CameraSource → VehicleDetector → WashLogicTracker
  - Controlar el FPS objetivo dinámicamente
  - Publicar eventos al EventBus sin tocar la UI directamente
  - Guardar estado periódicamente (anti-apagón)

Cambios respecto a la versión anterior:
  - Usa camera.start() / camera.stop() en lugar de camera.open() / release()
  - Lee frames con camera.get_current_frame() (deep copy protegida por Lock)
    en lugar de camera.read_frame() que ya no existe
  - El pipeline NO llama cap.read() en ningún punto; eso es exclusivo
    del hilo interno de CameraSource
"""

import time
import logging
import threading
import numpy as np
from typing import Optional

from core.camara import CameraSource
from core.detector import VehicleDetector
from core.seguimiento import WashLogicTracker
from core.event_bus import EventBus, EventType
from data.db_manager import DatabaseManager
from data.state_store import StateStore

logger = logging.getLogger(__name__)


class AIPipeline:
    """
    Bucle principal de IA. Se ejecuta en un hilo daemon.

    Flujo por ciclo:
      1. Leer frame via camera.get_current_frame() (copia profunda, thread-safe)
      2. Ejecutar detección con VehicleDetector
      3. Actualizar estado con WashLogicTracker
      4. Registrar lavados nuevos en DB
      5. Guardar estado periódicamente
      6. Publicar eventos al EventBus
      7. Dormir el tiempo necesario para respetar el FPS objetivo
    """

    def __init__(self,
                 camera: CameraSource,
                 detector: VehicleDetector,
                 tracker: WashLogicTracker,
                 db: DatabaseManager,
                 state_store: StateStore,
                 event_bus: EventBus,
                 precio_lavado: float,
                 state_save_interval: float = 10.0) -> None:

        self._camera        = camera
        self._detector      = detector
        self._tracker       = tracker
        self._db            = db
        self._state_store   = state_store
        self._event_bus     = event_bus
        self._precio        = precio_lavado
        self._save_interval = state_save_interval

        self._running = False
        self._thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Inicia la cámara y el hilo de procesamiento de IA."""
        if self._running:
            logger.warning("Pipeline ya está corriendo.")
            return
        self._running = True

        # Arrancar el hilo de captura de la cámara
        self._camera.start()

        self._thread = threading.Thread(
            target=self._loop,
            name="AIPipeline",
            daemon=True,
        )
        self._thread.start()
        logger.info("Pipeline iniciado.")

    def stop(self) -> None:
        """Detiene el bucle de IA y la cámara."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None
        # Detener el hilo de captura
        self._camera.stop()
        logger.info("Pipeline detenido.")

    # ------------------------------------------------------------------
    # Bucle principal (hilo de IA)
    # ------------------------------------------------------------------

    def _loop(self) -> None:
        self._event_bus.publish(
            EventType.STATUS_CHANGE,
            {"text": "🟢 Monitoreando", "color": "green"}
        )

        # Esperar a que la cámara tenga el primer frame listo
        if not self._camera.wait_for_first_frame(timeout=8.0):
            self._event_bus.publish(
                EventType.STATUS_CHANGE,
                {"text": "⚠️ No se pudo abrir la cámara", "color": "orange"}
            )
            logger.error("Timeout esperando el primer frame de la cámara.")
            return

        last_save_time = time.time()

        while self._running:
            cycle_start = time.monotonic()

            # 1. Captura — deep copy thread-safe desde el buffer de CameraSource
            frame: Optional[np.ndarray] = self._camera.get_current_frame()

            if frame is None:
                # Aún no hay frame o cámara reconectando
                if not self._camera.is_connected:
                    self._event_bus.publish(
                        EventType.STATUS_CHANGE,
                        {"text": "⚠️ Reconectando cámara...", "color": "orange"}
                    )
                time.sleep(0.2)
                continue

            # Si volvió a conectarse, restaurar estado de UI
            if not self._camera.is_connected:
                self._event_bus.publish(
                    EventType.STATUS_CHANGE,
                    {"text": "🟢 Monitoreando", "color": "green"}
                )

            # 2. Detección
            detections = self._detector.detect(frame)

            # 3. Tracking
            tracked = self._tracker.update(detections)

            # 4. Anotar frame con bounding boxes y publicar para la vista en vivo
            annotated = self._annotate_frame(frame, tracked)
            self._event_bus.publish(EventType.ANNOTATED_FRAME, annotated)

            # 5. Registrar lavados nuevos
            self._process_completed_washes(tracked, frame)

            # 6. Persistencia periódica (anti-apagón)
            now = time.time()
            if now - last_save_time >= self._save_interval:
                self._state_store.save(self._tracker.get_serializable_state())
                last_save_time = now

            # 7. Control de FPS
            elapsed = time.monotonic() - cycle_start
            sleep_t = self._camera.frame_interval - elapsed
            if sleep_t > 0:
                time.sleep(sleep_t)

    # ------------------------------------------------------------------
    # Registro de lavados
    # ------------------------------------------------------------------

    def _process_completed_washes(self,
                                   tracked: dict,
                                   frame: np.ndarray) -> None:
        for vid, data in tracked.items():
            if data['counted'] and not data.get('db_registered', False):
                self._db.registrar_lavado("vehiculo", self._precio)
                data['db_registered'] = True
                self._state_store.save(self._tracker.get_serializable_state())

                logger.info(
                    "Lavado registrado. Vehículo ID=%d precio=$%.2f", vid, self._precio
                )

                self._event_bus.publish(EventType.STATS_UPDATE)

                capture = self._crop_vehicle(frame, data['bbox'])
                if capture is not None:
                    self._event_bus.publish(EventType.CAPTURE_IMAGE, capture)

    @staticmethod
    def _annotate_frame(frame: np.ndarray, tracked: dict) -> np.ndarray:
        """
        Dibuja bounding boxes, IDs y progreso de lavado sobre el frame.

        Código de colores:
          - Amarillo  : vehículo detectado, temporizador en curso
          - Verde     : lavado completado (counted = True)

        Retorna una COPIA anotada; el frame original no se modifica
        (el tracker y el cropper lo siguen necesitando sin marcas).
        """
        import cv2 as _cv2

        out = frame.copy()
        now = time.time()

        # Paleta de colores BGR
        COLOR_TRACKING  = (0, 200, 255)   # amarillo-naranja
        COLOR_COMPLETED = (0, 220, 60)    # verde
        COLOR_TEXT_BG   = (20, 20, 20)    # fondo etiqueta
        FONT            = _cv2.FONT_HERSHEY_SIMPLEX
        FONT_SCALE      = 0.52
        THICKNESS_BOX   = 2
        THICKNESS_TEXT  = 1

        for vid, data in tracked.items():
            bbox = data.get('bbox')
            if not bbox:
                continue

            x1, y1, x2, y2 = bbox
            completed = data.get('counted', False)
            color = COLOR_COMPLETED if completed else COLOR_TRACKING

            # ── Bounding box ───────────────────────────────────────────
            _cv2.rectangle(out, (x1, y1), (x2, y2), color, THICKNESS_BOX)

            # ── Tiempo en escena ───────────────────────────────────────
            elapsed_s = int(now - data.get('first_seen', now))
            if completed:
                label = f"ID {vid}  LAVADO OK"
            else:
                label = f"ID {vid}  {elapsed_s}s"

            # ── Etiqueta con fondo ─────────────────────────────────────
            (tw, th), baseline = _cv2.getTextSize(
                label, FONT, FONT_SCALE, THICKNESS_TEXT
            )
            # Posicionar encima del box; si no cabe, ponerla dentro
            label_y = y1 - 6 if y1 - th - 10 >= 0 else y1 + th + 6
            bg_x1 = x1
            bg_y1 = label_y - th - baseline
            bg_x2 = x1 + tw + 6
            bg_y2 = label_y + baseline

            # Rectángulo de fondo semitransparente
            roi = out[max(0, bg_y1):bg_y2, max(0, bg_x1):bg_x2]
            if roi.size:
                dark = (roi * 0.45).astype(np.uint8)
                out[max(0, bg_y1):bg_y2, max(0, bg_x1):bg_x2] = dark

            _cv2.putText(
                out, label,
                (x1 + 3, label_y),
                FONT, FONT_SCALE, color, THICKNESS_TEXT,
                lineType=_cv2.LINE_AA,
            )

            # ── Barra de progreso del temporizador ─────────────────────
            if not completed:
                from config import get as _get_cfg
                min_wash = _get_cfg()["tracker"]["min_wash_time_seconds"]
                progress = min(elapsed_s / max(min_wash, 1), 1.0)
                bar_w    = x2 - x1
                bar_h    = 5
                bar_y    = y2 + 3
                # fondo gris
                _cv2.rectangle(
                    out,
                    (x1, bar_y), (x2, bar_y + bar_h),
                    (60, 60, 60), -1
                )
                # relleno de progreso
                _cv2.rectangle(
                    out,
                    (x1, bar_y),
                    (x1 + int(bar_w * progress), bar_y + bar_h),
                    COLOR_TRACKING, -1
                )

        # ── Overlay de FPS (esquina superior izquierda) ────────────────
        _cv2.putText(
            out, f"Vehiculos: {len(tracked)}",
            (8, 20), FONT, 0.5, (200, 200, 200), 1, _cv2.LINE_AA
        )

        return out

    @staticmethod
    def _crop_vehicle(frame: np.ndarray,
                      bbox: list) -> Optional[np.ndarray]:
        try:
            x1, y1, x2, y2 = bbox
            h, w = frame.shape[:2]
            x1 = max(0, x1)
            y1 = max(0, y1)
            x2 = min(w, x2)
            y2 = min(h, y2)
            if x2 <= x1 or y2 <= y1:
                return None
            return frame[y1:y2, x1:x2].copy()
        except Exception as exc:
            logger.warning("Error al recortar vehículo: %s", exc)
            return None