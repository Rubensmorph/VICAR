"""
SettingsModal VICAR — modal de Ajustes y Corte de Caja.

Protegido por PIN (configurable en settings.json → business.pin_settings).

Pestañas:
  1. Corte de Caja  — resumen por rango de fechas
  2. Configuración  — ajuste del precio de lavado (se guarda en settings.json)
"""

import json
import os
import logging
from datetime import date, timedelta

import customtkinter as ctk

from config import get as get_cfg
from data.db_manager import DatabaseManager

logger = logging.getLogger(__name__)

_SETTINGS_JSON_PATH = os.path.join(
    os.path.dirname(__file__), "..", "config", "settings.json"
)


class SettingsModal(ctk.CTkToplevel):
    """Modal bloqueante de ajustes y corte de caja."""

    def __init__(self, master, db: DatabaseManager) -> None:
        super().__init__(master)
        self._db  = db
        self._cfg = get_cfg()

        self.title("Ajustes — VICAR")
        self.geometry("520x480")
        self.resizable(False, False)
        self.grab_set()    # Bloquea interacción con la ventana principal
        self.focus_force()

        self._authenticated = False
        self._build_pin_screen()

    # ------------------------------------------------------------------
    # Pantalla de PIN
    # ------------------------------------------------------------------

    def _build_pin_screen(self) -> None:
        self._pin_frame = ctk.CTkFrame(self, fg_color="transparent")
        self._pin_frame.pack(expand=True)

        ctk.CTkLabel(
            self._pin_frame,
            text="🔒  Ingresa el PIN",
            font=ctk.CTkFont(size=20, weight="bold")
        ).pack(pady=(0, 20))

        self._pin_entry = ctk.CTkEntry(
            self._pin_frame,
            placeholder_text="PIN",
            show="●",
            width=200,
            justify="center",
            font=ctk.CTkFont(size=18),
        )
        self._pin_entry.pack(pady=(0, 10))
        self._pin_entry.bind("<Return>", lambda _: self._validate_pin())

        self._pin_error = ctk.CTkLabel(
            self._pin_frame, text="", text_color="red"
        )
        self._pin_error.pack()

        ctk.CTkButton(
            self._pin_frame,
            text="Ingresar",
            width=200,
            command=self._validate_pin
        ).pack(pady=10)

    def _validate_pin(self) -> None:
        entered = self._pin_entry.get().strip()
        correct = str(self._cfg["business"].get("pin_settings", "1234"))
        if entered == correct:
            self._pin_frame.destroy()
            self._build_main_screen()
        else:
            self._pin_error.configure(text="PIN incorrecto. Intenta de nuevo.")
            self._pin_entry.delete(0, "end")

    # ------------------------------------------------------------------
    # Pantalla principal (post-autenticación)
    # ------------------------------------------------------------------

    def _build_main_screen(self) -> None:
        tab_view = ctk.CTkTabview(self)
        tab_view.pack(fill="both", expand=True, padx=16, pady=16)

        tab_view.add("Corte de Caja")
        tab_view.add("Configuración")

        self._build_tab_corte(tab_view.tab("Corte de Caja"))
        self._build_tab_config(tab_view.tab("Configuración"))

    # ── Tab: Corte de Caja ─────────────────────────────────────────────

    def _build_tab_corte(self, parent) -> None:
        parent.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkLabel(parent, text="Fecha inicio (YYYY-MM-DD):").grid(
            row=0, column=0, padx=10, pady=(16, 4), sticky="e"
        )
        self._fecha_inicio = ctk.CTkEntry(parent, width=160)
        self._fecha_inicio.insert(0, str(date.today()))
        self._fecha_inicio.grid(row=0, column=1, padx=10, pady=(16, 4), sticky="w")

        ctk.CTkLabel(parent, text="Fecha fin (YYYY-MM-DD):").grid(
            row=1, column=0, padx=10, pady=4, sticky="e"
        )
        self._fecha_fin = ctk.CTkEntry(parent, width=160)
        self._fecha_fin.insert(0, str(date.today()))
        self._fecha_fin.grid(row=1, column=1, padx=10, pady=4, sticky="w")

        ctk.CTkButton(
            parent, text="Generar Corte", command=self._generar_corte
        ).grid(row=2, column=0, columnspan=2, pady=12)

        # Área de resultado
        self._corte_text = ctk.CTkTextbox(parent, height=220, state="disabled")
        self._corte_text.grid(
            row=3, column=0, columnspan=2, padx=10, pady=(0, 10), sticky="nsew"
        )
        parent.grid_rowconfigure(3, weight=1)

    def _generar_corte(self) -> None:
        inicio = self._fecha_inicio.get().strip()
        fin    = self._fecha_fin.get().strip()

        try:
            resumen = self._db.obtener_resumen_periodo(inicio, fin)
            total_d, total_a = self._db.obtener_total_periodo(inicio, fin)
        except Exception as e:
            logger.error("Error al generar corte: %s", e)
            return

        lines = [
            f"{'FECHA':<14} {'VEHÍCULOS':>10} {'INGRESOS':>14}",
            "─" * 42,
        ]
        for row in resumen:
            lines.append(
                f"{row['dia']:<14} {row['total_autos']:>10} "
                f"${row['total_dinero']:>12,.2f}"
            )
        lines += [
            "─" * 42,
            f"{'TOTAL':<14} {total_a:>10} ${total_d:>12,.2f}",
        ]

        self._corte_text.configure(state="normal")
        self._corte_text.delete("1.0", "end")
        self._corte_text.insert("end", "\n".join(lines))
        self._corte_text.configure(state="disabled")

    # ── Tab: Configuración ─────────────────────────────────────────────

    def _build_tab_config(self, parent) -> None:
        parent.grid_columnconfigure(1, weight=1)

        # Precio de lavado
        ctk.CTkLabel(parent, text="Precio por lavado ($):").grid(
            row=0, column=0, padx=16, pady=(20, 6), sticky="e"
        )
        self._precio_entry = ctk.CTkEntry(parent, width=120)
        self._precio_entry.insert(
            0, str(self._cfg["business"]["precio_lavado"])
        )
        self._precio_entry.grid(row=0, column=1, padx=16, pady=(20, 6), sticky="w")

        # Fuente de cámara
        ctk.CTkLabel(parent, text="Fuente de cámara:").grid(
            row=1, column=0, padx=16, pady=6, sticky="e"
        )
        self._cam_entry = ctk.CTkEntry(parent, width=260)
        self._cam_entry.insert(0, str(self._cfg["camera"]["source"]))
        self._cam_entry.grid(row=1, column=1, padx=16, pady=6, sticky="w")

        ctk.CTkLabel(
            parent,
            text="(0 = webcam, rtsp://usuario:clave@ip:554/stream = IP cam)",
            font=ctk.CTkFont(size=10),
            text_color="gray"
        ).grid(row=2, column=0, columnspan=2, pady=(0, 12))

        # FPS objetivo
        ctk.CTkLabel(parent, text="FPS objetivo:").grid(
            row=3, column=0, padx=16, pady=6, sticky="e"
        )
        self._fps_entry = ctk.CTkEntry(parent, width=80)
        self._fps_entry.insert(0, str(self._cfg["camera"]["target_fps"]))
        self._fps_entry.grid(row=3, column=1, padx=16, pady=6, sticky="w")

        self._save_status = ctk.CTkLabel(parent, text="", text_color="green")
        self._save_status.grid(row=4, column=0, columnspan=2, pady=8)

        ctk.CTkButton(
            parent, text="💾  Guardar cambios", command=self._guardar_config
        ).grid(row=5, column=0, columnspan=2, pady=(0, 16))

    def _guardar_config(self) -> None:
        """Guarda los cambios en settings.json."""
        try:
            precio = float(self._precio_entry.get().strip())
            fps    = int(self._fps_entry.get().strip())
            source_raw = self._cam_entry.get().strip()
            # Intentar parsear como int (índice) o dejar como string (URL RTSP)
            try:
                source = int(source_raw)
            except ValueError:
                source = source_raw

            # Modificar el dict en memoria
            self._cfg["business"]["precio_lavado"]  = precio
            self._cfg["camera"]["target_fps"]        = fps
            self._cfg["camera"]["source"]            = source

            # Guardar a disco
            abs_path = os.path.abspath(_SETTINGS_JSON_PATH)
            with open(abs_path, "w", encoding="utf-8") as f:
                json.dump(self._cfg, f, indent=2, ensure_ascii=False)

            self._save_status.configure(
                text="✅ Guardado. Reinicia el monitoreo para aplicar cambios.",
                text_color="green"
            )
            logger.info("settings.json actualizado desde la UI.")
        except (ValueError, OSError) as e:
            self._save_status.configure(
                text=f"❌ Error: {e}", text_color="red"
            )
            logger.error("Error al guardar configuración: %s", e)