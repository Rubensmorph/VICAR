"""
StateStore VICAR — persistencia anti-apagón del tracker.

Separado del DatabaseManager porque:
  - Se escribe con mucha más frecuencia (cada 10s vs. por lavado)
  - Es estado temporal (no es un registro de negocio)
  - Usar un JSON en disco es más rápido y ligero que SQLite para este caso

Formato del archivo: JSON plano con el estado serializable del tracker.
"""

import json
import os
import logging
from typing import Optional

logger = logging.getLogger(__name__)

_DEFAULT_PATH = "data/tracker_state.json"


class StateStore:
    """Guarda y recupera el estado del WashLogicTracker en un archivo JSON."""

    def __init__(self, path: str = _DEFAULT_PATH) -> None:
        self._path = path
        # Asegurar que el directorio existe
        os.makedirs(os.path.dirname(self._path), exist_ok=True)

    def save(self, state: dict) -> None:
        """
        Guarda el estado en disco de forma atómica.
        Escribe en un archivo temporal y luego renombra para evitar
        archivos corruptos si se corta la energía en medio de la escritura.
        """
        tmp_path = self._path + ".tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(state, f, default=str)
            os.replace(tmp_path, self._path)  # rename atómico en POSIX
            logger.debug("Estado del tracker guardado.")
        except OSError as e:
            logger.error("Error al guardar estado del tracker: %s", e)

    def load(self) -> Optional[dict]:
        """
        Carga el estado desde disco.
        Retorna None si el archivo no existe o está corrupto.
        """
        if not os.path.exists(self._path):
            logger.info("No existe archivo de estado previo.")
            return None
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                state = json.load(f)
            logger.info(
                "Estado del tracker recuperado: %d vehículos.", len(state)
            )
            return state
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("Archivo de estado corrupto o ilegible: %s", e)
            return None

    def clear(self) -> None:
        """Elimina el archivo de estado (útil al iniciar un nuevo turno)."""
        try:
            if os.path.exists(self._path):
                os.remove(self._path)
                logger.info("Estado del tracker eliminado.")
        except OSError as e:
            logger.error("Error al eliminar estado: %s", e)