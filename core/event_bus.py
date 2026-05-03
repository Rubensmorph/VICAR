"""
Event Bus — desacopla el hilo de IA de la UI.

El hilo de IA publica eventos mediante `publish()`.
El hilo principal (Tkinter) los consume con `drain()` dentro de un `after()` periódico.

Tipos de eventos:
  - VEHICLE_COUNTED  : un lavado fue contabilizado
  - STATUS_CHANGE    : cambio de estado de la cámara / sistema
  - STATS_UPDATE     : solicitud de refresco de estadísticas
"""

import queue
import logging
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any

from config.constantes import EVENT_QUEUE_MAXSIZE

logger = logging.getLogger(__name__)


class EventType(Enum):
    VEHICLE_COUNTED = auto()
    STATUS_CHANGE   = auto()
    STATS_UPDATE    = auto()
    CAPTURE_IMAGE   = auto()   # frame recortado del vehículo contabilizado
    ANNOTATED_FRAME = auto()   # frame BGR con bounding boxes dibujados (vista en vivo)


@dataclass
class Event:
    type: EventType
    payload: Any = field(default=None)


class EventBus:
    """Cola thread-safe para pasar eventos del hilo IA → hilo UI."""

    def __init__(self) -> None:
        self._queue: queue.Queue[Event] = queue.Queue(maxsize=EVENT_QUEUE_MAXSIZE)

    def publish(self, event_type: EventType, payload: Any = None) -> None:
        """Publica un evento. Si la cola está llena, descarta el evento más antiguo."""
        event = Event(type=event_type, payload=payload)
        try:
            self._queue.put_nowait(event)
        except queue.Full:
            # En edge: mejor perder un evento que bloquear el hilo de IA
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            self._queue.put_nowait(event)

    def drain(self) -> list[Event]:
        """Extrae todos los eventos pendientes. Llamar desde el hilo principal."""
        events: list[Event] = []
        while True:
            try:
                events.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return events