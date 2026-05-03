"""
Constantes fijas del sistema VICAR.
Valores que no cambian en runtime (a diferencia de settings.json).
"""

APP_NAME = "VICAR"
APP_FULL_NAME = "Visión Computacional para Análisis y Registro Vehicular"
APP_VERSION = "1.1.0"

# Tamaño de imagen para el visor del dashboard
CAPTURE_DISPLAY_WIDTH = 400
CAPTURE_DISPLAY_HEIGHT = 300

# Intervalo (ms) en que el hilo principal drena el event_bus
UI_POLL_INTERVAL_MS = 60

# Máximo de eventos acumulados en la cola antes de descartarlos
EVENT_QUEUE_MAXSIZE = 50