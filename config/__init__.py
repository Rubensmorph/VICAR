"""
Módulo de configuración VICAR.
Carga settings.json una sola vez y lo expone como diccionario global.
"""

import json
import os
import logging

logger = logging.getLogger(__name__)

_SETTINGS_PATH = os.path.join(os.path.dirname(__file__), "settings.json")
_settings: dict = {}


def load() -> dict:
    """Carga settings.json desde disco. Llama una sola vez al inicio."""
    global _settings
    try:
        with open(_SETTINGS_PATH, "r", encoding="utf-8") as f:
            _settings = json.load(f)
        logger.info("Configuración cargada desde %s", _SETTINGS_PATH)
    except FileNotFoundError:
        logger.error("No se encontró settings.json en %s", _SETTINGS_PATH)
        raise
    except json.JSONDecodeError as e:
        logger.error("settings.json tiene formato inválido: %s", e)
        raise
    return _settings


def get() -> dict:
    """Retorna la configuración ya cargada. Carga automáticamente si es necesario."""
    if not _settings:
        load()
    return _settings