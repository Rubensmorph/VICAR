import customtkinter as ctk

class Sidebar(ctk.CTkFrame):
    """
    Panel lateral de controles (Sidebar) para VICAR.
    Contiene los botones principales de operación y acceso a ajustes.
    """
    def __init__(self, master, on_start, on_stop, on_settings, on_live_view, **kwargs):
        super().__init__(master, corner_radius=0, **kwargs)

        # ── Configuración de Estilo ────────────────────────────────────
        # Fuente más grande para mejor accesibilidad táctil
        btn_font = ctk.CTkFont(size=16, weight="bold")
        btn_height = 45

        # ── Título / Logo ──────────────────────────────────────────────
        self.logo_label = ctk.CTkLabel(
            self,
            text="VICAR",
            font=ctk.CTkFont(size=24, weight="bold")
        )
        self.logo_label.grid(row=0, column=0, padx=20, pady=(20, 30))

        # ── Controles de Monitoreo ─────────────────────────────────────
        # 1. Botón Iniciar
        self.btn_start = ctk.CTkButton(
            self,
            text="▶ Iniciar",
            command=on_start,
            height=btn_height,
            font=btn_font
        )
        self.btn_start.grid(row=1, column=0, padx=20, pady=10, sticky="ew")

        # 2. Botón Detener
        self.btn_stop = ctk.CTkButton(
            self,
            text="⏹ Detener",
            command=on_stop,
            height=btn_height,
            font=btn_font,
            fg_color="#c0392b",   # Rojo para denotar "Stop"
            hover_color="#922b21"
        )
        self.btn_stop.grid(row=2, column=0, padx=20, pady=10, sticky="ew")

        # ── Visor de Cámara ────────────────────────────────────────────
        # 3. Botón Ver Cámara en Vivo (Nuevo)
        self.btn_live = ctk.CTkButton(
            self,
            text="👁 Cámara en Vivo",
            command=on_live_view,
            height=btn_height,
            font=btn_font,
            fg_color="#2980b9",   # Azul para diferenciarlo de las acciones core
            hover_color="#1f618d"
        )
        self.btn_live.grid(row=3, column=0, padx=20, pady=10, sticky="ew")

        # ── Configuración ──────────────────────────────────────────────
        # 4. Botón Ajustes (Al fondo)
        self.btn_settings = ctk.CTkButton(
            self,
            text="⚙ Ajustes",
            command=on_settings,
            height=btn_height,
            font=btn_font,
            fg_color="transparent",
            border_width=2,
            text_color=("gray10", "#DCE4EE")
        )
        # Usamos un pady superior más grande para empujarlo hacia abajo
        self.btn_settings.grid(row=4, column=0, padx=20, pady=(50, 20), sticky="ew")

    # ------------------------------------------------------------------
    # Actualización de Estado de la UI
    # ------------------------------------------------------------------
    def set_monitoring_state(self, is_running: bool) -> None:
        """Habilita o deshabilita botones según el estado del pipeline."""
        if is_running:
            self.btn_start.configure(state="disabled")
            self.btn_stop.configure(state="normal")
        else:
            self.btn_start.configure(state="normal")
            self.btn_stop.configure(state="disabled")