"""
Dashboard VICAR — panel principal de información.

Métodos de vista en vivo añadidos:
  - set_live_frame()  : muestra el frame actual de la cámara
  - clear_live_view() : regresa el visor al estado "esperando"
  - update_capture()  : muestra el recorte del vehículo contabilizado

La referencia CTkImage se gestiona en VicarApp._update_live_view() para
mantener UN SOLO objeto vivo a la vez y evitar acumulación en memoria.
"""

import logging
import cv2
import numpy as np
from PIL import Image
import customtkinter as ctk
from typing import Optional
from config.constantes import CAPTURE_DISPLAY_WIDTH, CAPTURE_DISPLAY_HEIGHT

logger = logging.getLogger(__name__)

_ACCENT_COLOR = "#00ffcc"
_CARD_COLOR   = "#2b2b2b"


class Dashboard(ctk.CTkFrame):
    """Panel principal con estadísticas y visor de captura."""

    def __init__(self, master, **kwargs) -> None:
        super().__init__(master, corner_radius=10, **kwargs)
        self.grid_columnconfigure((0, 1), weight=1)

        # Referencia interna para capturas de lavados completos
        # (distinta de la referencia de la vista en vivo en VicarApp)
        self._capture_ctk_image: Optional[ctk.CTkImage] = None

        self._build()

    def _build(self) -> None:
        # ── Fila 0: Tarjetas de estadísticas ──────────────────────────
        self._lbl_autos_val    = self._stat_card(row=0, col=0, title="Vehículos Hoy")
        self._lbl_ingresos_val = self._stat_card(row=0, col=1, title="Ingresos Estimados")

        # ── Fila 1: Visor principal (vista en vivo + captura) ──────────
        self._capture_label = ctk.CTkLabel(
            self,
            text="Esperando primera captura...",
            fg_color="black",
            text_color="#555",
            width=CAPTURE_DISPLAY_WIDTH,
            height=CAPTURE_DISPLAY_HEIGHT,
            corner_radius=8,
        )
        self._capture_label.grid(
            row=1, column=0, columnspan=2,
            padx=20, pady=(10, 0), sticky="nsew"
        )

        # ── Fila 2: Estado del sistema ─────────────────────────────────
        self._status_label = ctk.CTkLabel(
            self,
            text="Estado: Sistema inactivo",
            text_color="gray",
            font=ctk.CTkFont(size=12),
        )
        self._status_label.grid(
            row=2, column=0, columnspan=2, pady=(8, 16)
        )

    def _stat_card(self, row: int, col: int, title: str) -> ctk.CTkLabel:
        """Crea una tarjeta de estadística y retorna el label del valor."""
        card = ctk.CTkFrame(self, fg_color=_CARD_COLOR, corner_radius=8)
        card.grid(row=row, column=col, padx=10, pady=10, sticky="ew")

        ctk.CTkLabel(
            card, text=title,
            font=ctk.CTkFont(size=14),
            text_color="#aaa"
        ).pack(pady=(12, 0))

        val_label = ctk.CTkLabel(
            card,
            text="—",
            font=ctk.CTkFont(size=38, weight="bold"),
            text_color=_ACCENT_COLOR,
        )
        val_label.pack(pady=(0, 12))
        return val_label

    # ------------------------------------------------------------------
    # API pública
    # ------------------------------------------------------------------

    def update_stats(self, total_autos: int, total_dinero: float) -> None:
        """Actualiza las tarjetas de estadísticas."""
        self._lbl_autos_val.configure(text=str(total_autos))
        self._lbl_ingresos_val.configure(text=f"${total_dinero:,.2f}")

    def set_status(self, text: str, color: str = "white") -> None:
        """Actualiza la barra de estado inferior."""
        self._status_label.configure(
            text=f"Estado: {text}",
            text_color=color,
        )

    def set_live_frame(self, ctk_image: ctk.CTkImage) -> None:
        """
        Muestra el frame en vivo recibido desde VicarApp._update_live_view().

        La referencia a ctk_image vive en VicarApp._current_ctk_image,
        no aquí, para evitar que este widget acumule referencias viejas.
        """
        self._capture_label.configure(image=ctk_image, text="")

    def clear_live_view(self) -> None:
        """Restaura el visor a su estado inicial (al detener el monitoreo)."""
        self._capture_label.configure(image="", text="Monitoreo detenido.")

    def update_capture(self, cv2_frame: np.ndarray) -> None:
        """
        Muestra el recorte del último vehículo contabilizado.

        Esta imagen es distinta de la vista en vivo: persiste en pantalla
        como confirmación visual del lavado registrado.
        """
        try:
            rgb = cv2.cvtColor(cv2_frame, cv2.COLOR_BGR2RGB)
            pil = Image.fromarray(rgb)
            # Guardar referencia interna para este tipo de imagen
            self._capture_ctk_image = ctk.CTkImage(
                light_image = pil,
                dark_image  = pil,
                size        = (CAPTURE_DISPLAY_WIDTH, CAPTURE_DISPLAY_HEIGHT),
            )
            self._capture_label.configure(
                image = self._capture_ctk_image,
                text  = "",
            )
        except Exception as exc:
            logger.warning("Error al mostrar captura de vehículo: %s", exc)