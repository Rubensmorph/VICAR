"""
CameraSource VICAR — captura de video thread-safe.

Correcciones aplicadas:
  1. Lock explícito en cada acceso al buffer (threading.Lock)
  2. Deep copy (frame.copy()) antes de exponer el frame al exterior
  3. Forzado de TCP para streams RTSP (evita corrupción H.264 por UDP)
  4. Hilo de captura dedicado que nunca comparte el objeto VideoCapture
     con ningún otro hilo — el único que llama cap.read() es el hilo
     de captura; la UI solo lee una copia ya guardada.
  5. Redimensión temprana dentro del hilo de captura (antes de guardar
     en el buffer) para no procesar resoluciones altas innecesariamente.
  6. Reconexión automática con back-off exponencial.
"""

import os
import time
import logging
import threading
import cv2
import numpy as np
from typing import Optional

logger = logging.getLogger(__name__)


class CameraSource:
    """
    Fuente de video thread-safe para dispositivos edge.

    El hilo interno de captura es el ÚNICO propietario de VideoCapture.
    Cualquier otro hilo obtiene una copia profunda del último frame
    a través de get_current_frame(), protegida por un Lock.
    """

    def __init__(
        self,
        source,
        target_fps: int = 5,
        reconnect_delay: float = 3.0,
        frame_width: int = 640,
        frame_height: int = 480,
    ) -> None:
        self.source          = source
        self.target_fps      = max(1, target_fps)
        self.reconnect_delay = reconnect_delay
        self.frame_width     = frame_width
        self.frame_height    = frame_height

        # ── Buffer compartido ──────────────────────────────────────────
        # Solo el hilo de captura escribe; cualquier hilo puede leer
        # PERO solo a través de get_current_frame() que usa el lock.
        self._frame_lock:   threading.Lock        = threading.Lock()
        self._latest_frame: Optional[np.ndarray]  = None
        self._frame_ready:  threading.Event       = threading.Event()

        # ── Control del hilo ──────────────────────────────────────────
        self._stop_event:   threading.Event       = threading.Event()
        self._thread:       Optional[threading.Thread] = None

        # ── Estado público (lectura sin lock, son atómicos en CPython) ─
        self.is_connected: bool = False

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Lanza el hilo de captura en background."""
        if self._thread and self._thread.is_alive():
            logger.warning("CameraSource ya está corriendo.")
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._capture_loop,
            name="CameraCapture",
            daemon=True,
        )
        self._thread.start()
        logger.info("Hilo de captura iniciado (fuente=%s).", self.source)

    def stop(self) -> None:
        """Señaliza al hilo que se detenga y espera a que termine."""
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=6)
            self._thread = None
        self.is_connected = False
        logger.info("CameraSource detenida.")

    # ------------------------------------------------------------------
    # API pública — llamada desde CUALQUIER hilo (incluida la UI)
    # ------------------------------------------------------------------

    def get_current_frame(self) -> Optional[np.ndarray]:
        """
        Retorna una COPIA PROFUNDA del último frame capturado.

        Retorna None si todavía no hay ningún frame disponible.

        El deep copy es obligatorio: el hilo de captura puede
        sobreescribir el buffer en el siguiente ciclo mientras la UI
        aún está procesando el frame anterior.
        """
        with self._frame_lock:
            if self._latest_frame is None:
                return None
            return self._latest_frame.copy()   # <-- deep copy crítico

    def wait_for_first_frame(self, timeout: float = 5.0) -> bool:
        """Bloquea hasta que el primer frame esté disponible o se agote el timeout."""
        return self._frame_ready.wait(timeout=timeout)

    @property
    def frame_interval(self) -> float:
        return 1.0 / self.target_fps

    # ------------------------------------------------------------------
    # Hilo de captura (PROPIETARIO EXCLUSIVO de VideoCapture)
    # ------------------------------------------------------------------

    def _capture_loop(self) -> None:
        """
        Bucle interno del hilo de captura.

        REGLA DE ORO: VideoCapture se crea, usa y destruye ÚNICAMENTE
        dentro de este método. Ningún otro hilo toca el objeto cap.
        """
        backoff = self.reconnect_delay

        while not self._stop_event.is_set():
            cap = self._open_capture()

            if cap is None:
                logger.warning("Reintentando en %.1fs...", backoff)
                self._stop_event.wait(timeout=backoff)
                backoff = min(backoff * 1.5, 30.0)   # back-off exponencial
                continue

            backoff = self.reconnect_delay   # resetear back-off tras éxito
            self.is_connected = True
            logger.info("Camara conectada: %s", self.source)

            self._read_loop(cap)

            # Si llegamos aquí, la lectura falló → liberar y reconectar
            cap.release()
            self.is_connected = False
            logger.warning("Conexion perdida, reconectando en %.1fs...", backoff)
            self._stop_event.wait(timeout=backoff)

    def _open_capture(self) -> Optional[cv2.VideoCapture]:
        """
        Abre VideoCapture con las opciones correctas según el tipo de fuente.

        Para RTSP: fuerza TCP para evitar paquetes UDP incompletos que
        corrompen el decodificador H.264 y producen heap corruption.
        """
        source = self.source
        is_rtsp = isinstance(source, str) and source.lower().startswith("rtsp")

        if is_rtsp:
            # Forzar RTSP over TCP antes de abrir el VideoCapture.
            # Esta variable de entorno es leída por el backend FFmpeg de OpenCV.
            os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"
            cap = cv2.VideoCapture(source, cv2.CAP_FFMPEG)
        else:
            cap = cv2.VideoCapture(source)

        if not cap.isOpened():
            logger.error("No se pudo abrir la fuente: %s", source)
            if is_rtsp:
                # Limpiar variable para no afectar otras aperturas
                os.environ.pop("OPENCV_FFMPEG_CAPTURE_OPTIONS", None)
            return None

        # Configurar resolución y buffer mínimo
        cap.set(cv2.CAP_PROP_FRAME_WIDTH,  self.frame_width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.frame_height)

        # Buffer de 1 frame: siempre tenemos el frame más reciente,
        # sin frames acumulados en cola (reduce latencia y uso de RAM).
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        if is_rtsp:
            # Timeouts de red para detectar pérdida de señal rápidamente
            cap.set(cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000)
            cap.set(cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000)
            os.environ.pop("OPENCV_FFMPEG_CAPTURE_OPTIONS", None)

        return cap

    def _read_loop(self, cap: cv2.VideoCapture) -> None:
        """
        Lee frames continuamente y los deposita en el buffer compartido.

        Se ejecuta dentro del hilo de captura.
        Retorna cuando ocurre un error de lectura o se solicita stop.
        """
        interval = self.frame_interval
        consecutive_failures = 0
        max_failures = 10

        while not self._stop_event.is_set():
            t0 = time.monotonic()

            ret, raw_frame = cap.read()

            if not ret or raw_frame is None:
                consecutive_failures += 1
                logger.warning(
                    "Error de lectura (%d/%d).", consecutive_failures, max_failures
                )
                if consecutive_failures >= max_failures:
                    logger.error("Demasiados errores consecutivos. Reconectando.")
                    return   # sale de _read_loop → _capture_loop reconecta
                time.sleep(0.1)
                continue

            consecutive_failures = 0

            # ── Redimensión temprana (dentro del hilo de captura) ──────
            # El buffer siempre contiene frames del tamaño de la UI.
            # Ni la UI ni el detector procesan resoluciones innecesarias.
            h, w = raw_frame.shape[:2]
            if w != self.frame_width or h != self.frame_height:
                raw_frame = cv2.resize(
                    raw_frame,
                    (self.frame_width, self.frame_height),
                    interpolation=cv2.INTER_LINEAR,
                )

            # ── Escritura en el buffer (sección crítica mínima) ────────
            # raw_frame ya es un objeto numpy independiente devuelto por
            # cap.read(); no necesitamos .copy() aquí.
            # La copia se hace en get_current_frame() al entregarlo.
            with self._frame_lock:
                self._latest_frame = raw_frame

            # Señalizar que ya hay al menos un frame disponible
            if not self._frame_ready.is_set():
                self._frame_ready.set()

            # ── Control de FPS ─────────────────────────────────────────
            elapsed = time.monotonic() - t0
            sleep_t = interval - elapsed
            if sleep_t > 0:
                time.sleep(sleep_t)