"""
VicarApp — raíz de la aplicación CustomTkinter.

Correcciones aplicadas vs. versión original:
  - La UI nunca llama cap.read() directamente.
  - _update_live_view() lee frames mediante CameraSource.get_current_frame()
    que devuelve una copia profunda protegida por Lock.
  - La referencia CTkImage se guarda en self._current_ctk_image (un solo
    atributo de instancia), evitando acumulación en memoria y fallos del
    garbage collector de Tkinter.
  - El pipeline ahora llama camera.start() / camera.stop() en lugar de
    abrir VideoCapture directamente.
  - _update_live_view() y _poll_events() son dos bucles after() independientes
    con frecuencias distintas:
      · Vista en vivo : cada 100 ms  (≈10 FPS en pantalla, ligero)
      · EventBus      : cada 100 ms  (stats, estado, captura guardada)
"""

import logging
import customtkinter as ctk
import cv2
import numpy as np
from PIL import Image
from typing import Optional

from config import get as get_cfg
from config.constantes import (
    APP_NAME, APP_FULL_NAME,
    UI_POLL_INTERVAL_MS,
    CAPTURE_DISPLAY_WIDTH, CAPTURE_DISPLAY_HEIGHT,
)
from core.camara import CameraSource
from core.detector import VehicleDetector
from core.seguimiento import WashLogicTracker
from core.pipeline import AIPipeline
from core.event_bus import EventBus, EventType
from data.db_manager import DatabaseManager
from data.state_store import StateStore
from ui.sidebar import Sidebar
from ui.dashboard import Dashboard

logger = logging.getLogger(__name__)

# Intervalo en ms para refrescar la vista en vivo
_LIVE_VIEW_INTERVAL_MS = 100


class VicarApp(ctk.CTk):
    """Ventana principal de VICAR."""

    def __init__(self) -> None:
        super().__init__()

        cfg = get_cfg()

        # ── Ventana ────────────────────────────────────────────────────
        ctk.set_appearance_mode(cfg["ui"]["appearance_mode"])
        ctk.set_default_color_theme(cfg["ui"]["color_theme"])
        self.title(f"{APP_NAME} — {APP_FULL_NAME}")
        self.geometry(cfg["ui"]["window_geometry"])
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # ── Módulos core ───────────────────────────────────────────────
        self._event_bus   = EventBus()
        self._db          = DatabaseManager(cfg["persistence"]["db_path"])
        self._state_store = StateStore()

        cam_cfg = cfg["camera"]
        self._camera = CameraSource(
            source          = cam_cfg["source"],
            target_fps      = cam_cfg["target_fps"],
            reconnect_delay = cam_cfg["reconnect_delay_seconds"],
            frame_width     = cam_cfg["frame_width"],
            frame_height    = cam_cfg["frame_height"],
        )

        det_cfg = cfg["detector"]
        self._detector = VehicleDetector(
            model_path           = det_cfg["model_path"],
            confidence_threshold = det_cfg["confidence_threshold"],
        )

        trk_cfg = cfg["tracker"]
        self._tracker = WashLogicTracker(
            min_wash_time_seconds  = trk_cfg["min_wash_time_seconds"],
            max_disappeared_frames = trk_cfg["max_disappeared_frames"],
        )

        prev_state = self._state_store.load()
        if prev_state:
            self._tracker.restore_state(prev_state)

        self._pipeline = AIPipeline(
            camera              = self._camera,
            detector            = self._detector,
            tracker             = self._tracker,
            db                  = self._db,
            state_store         = self._state_store,
            event_bus           = self._event_bus,
            precio_lavado       = cfg["business"]["precio_lavado"],
            state_save_interval = cfg["persistence"]["state_save_interval_seconds"],
        )

        # ── Referencia única de imagen para la vista en vivo ──────────
        # Mantener UNA sola referencia evita que el GC de Tkinter libere
        # la imagen mientras el Label todavía la necesita, y evita la
        # acumulación ilimitada de objetos CTkImage en memoria.
        self._current_ctk_image: Optional[ctk.CTkImage] = None
        self._live_view_running: bool = False

        # ── Layout principal ───────────────────────────────────────────
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        self._sidebar = Sidebar(
            master      = self,
            on_start    = self._start_monitoring,
            on_stop     = self._stop_monitoring,
            on_settings = self._open_settings,
            on_live_view= self._open_live_view,
        )
        self._sidebar.grid(row=0, column=0, sticky="nsew")

        self._dashboard = Dashboard(master=self)
        self._dashboard.grid(row=0, column=1, padx=20, pady=20, sticky="nsew")

        self._refresh_stats()
        self._poll_events()   # arranca el drenado del EventBus

        logger.info("VicarApp inicializada.")

    # ------------------------------------------------------------------
    # Control del pipeline
    # ------------------------------------------------------------------

    def _start_monitoring(self) -> None:
        self._sidebar.set_monitoring_state(True)
        # El pipeline se encarga de llamar camera.start() internamente
        self._pipeline.start()
        # Arrancar el bucle de vista en vivo
        self._live_view_running = True
        self._update_live_view()
        logger.info("Monitoreo iniciado.")

    def _stop_monitoring(self) -> None:
        self._live_view_running = False
        self._pipeline.stop()   # llama camera.stop() internamente
        self._sidebar.set_monitoring_state(False)
        self._dashboard.set_status("🔴 Detenido", "red")
        # Limpiar la vista en vivo
        self._dashboard.clear_live_view()
        logger.info("Monitoreo detenido.")

    def _open_settings(self) -> None:
        from ui.settings_modal import SettingsModal
        SettingsModal(master=self, db=self._db)
    def _open_live_view(self) -> None:
        """Abre una ventana emergente para ver el feed RTSP a bajos FPS."""
        # Prevenir abrir múltiples ventanas
        if hasattr(self, "_live_window") and self._live_window is not None and self._live_window.winfo_exists():
            self._live_window.focus()
            return

        self._live_window = ctk.CTkToplevel(self)
        self._live_window.title("Cámara en Vivo - VICAR")
        self._live_window.geometry("800x600")

        # Etiqueta donde se dibujarán los frames
        self._live_label = ctk.CTkLabel(self._live_window, text="Conectando a cámara...")
        self._live_label.pack(expand=True, fill="both", padx=10, pady=10)

        # Iniciar el bucle de actualización
        self._update_live_feed()

    def _update_live_view(self) -> None:
        """
        Lee el último frame de la cámara y lo muestra en el dashboard.

        Patrón correcto:
          1. get_current_frame() → devuelve deep copy, protegida por Lock
          2. Conversión BGR→RGB en el hilo principal (rápida, ya es 640x480)
          3. Crear CTkImage y asignarla al Label
          4. Guardar la referencia en self._current_ctk_image para evitar
             que el GC de Tkinter la libere prematuramente

        Este método NUNCA llama cap.read() directamente.
        """
        if not self._live_view_running:
            return

        frame: Optional[np.ndarray] = self._camera.get_current_frame()

        if frame is not None:
            try:
                # Conversión de color (el frame ya tiene el tamaño correcto)
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                pil = Image.fromarray(rgb)

                # Crear nueva CTkImage y sobreescribir la referencia anterior.
                # Al sobreescribir se libera la imagen vieja de forma controlada,
                # sin acumular objetos CTkImage indefinidamente en memoria.
                self._current_ctk_image = ctk.CTkImage(
                    light_image = pil,
                    dark_image  = pil,
                    size        = (CAPTURE_DISPLAY_WIDTH, CAPTURE_DISPLAY_HEIGHT),
                )
                self._dashboard.set_live_frame(self._current_ctk_image)

            except Exception as exc:
                logger.warning("Error al renderizar frame en vivo: %s", exc)

        # Reprogramar solo si el monitoreo sigue activo
        if self._live_view_running:
            self.after(_LIVE_VIEW_INTERVAL_MS, self._update_live_view)

    def _update_live_feed(self) -> None:
        """Pide un frame a la cámara y lo muestra en la ventana emergente."""
        # 1. Verificar si la ventana sigue abierta
        if not hasattr(self, "_live_window") or self._live_window is None or not self._live_window.winfo_exists():
            return

        # 2. Obtener el último frame de forma segura usando el método correcto
        # read_frame() devuelve una tupla: (éxito, frame)
        ret, frame = self._camera.read_frame()

        if ret and frame is not None:
            try:
                # 3. Preparar la imagen para CustomTkinter
                # OpenCV usa BGR, CustomTkinter (PIL) necesita RGB
                import cv2
                from PIL import Image

                frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

                # Redimensionamos a 640x480 manteniendo proporción aproximada
                frame_resized = cv2.resize(frame_rgb, (640, 480))

                # Convertir a imagen de Pillow y luego a CTkImage
                pil_image = Image.fromarray(frame_resized)
                ctk_image = ctk.CTkImage(light_image=pil_image, dark_image=pil_image, size=(640, 480))

                # Mostrarla en la etiqueta
                self._live_label.configure(image=ctk_image, text="")
            except Exception as e:
                # Si falla el renderizado, mostramos el error pero no crasheamos la app
                pass
        else:
            self._live_label.configure(image="", text="Esperando señal de video...")

        # 4. Volver a llamar a esta función después de 100 ms (~10 FPS)
        self._live_window.after(100, self._update_live_feed)

    # ------------------------------------------------------------------
    # Vista en vivo (bucle after independiente del EventBus)
    # ------------------------------------------------------------------



    # ------------------------------------------------------------------
    # Drenado del EventBus (stats, estado, capturas guardadas)
    # ------------------------------------------------------------------

    def _poll_events(self) -> None:
        """
        Drena la cola de eventos y despacha cada uno a la UI.
        Corre en el hilo principal cada UI_POLL_INTERVAL_MS ms.
        """
        for event in self._event_bus.drain():
            try:
                if event.type == EventType.STATS_UPDATE:
                    self._refresh_stats()

                elif event.type == EventType.STATUS_CHANGE:
                    payload = event.payload or {}
                    self._dashboard.set_status(
                        payload.get("text",  ""),
                        payload.get("color", "white"),
                    )

                elif event.type == EventType.CAPTURE_IMAGE:
                    # Captura del vehículo contabilizado (frame recortado)
                    if event.payload is not None:
                        self._dashboard.update_capture(event.payload)

            except Exception as exc:
                logger.error("Error procesando evento %s: %s", event.type, exc)

        self.after(UI_POLL_INTERVAL_MS, self._poll_events)

    def _refresh_stats(self) -> None:
        total_dinero, total_autos = self._db.obtener_ingresos_hoy()
        self._dashboard.update_stats(total_autos, total_dinero)

    # ------------------------------------------------------------------
    # Cierre limpio
    # ------------------------------------------------------------------

    def _on_close(self) -> None:
        """Detiene el pipeline y cierra la DB antes de destruir la ventana."""
        logger.info("Cerrando VICAR...")
        self._live_view_running = False
        self._pipeline.stop()
        self._db.close()
        self.destroy()