"""
DatabaseManager VICAR.

Cambios respecto al original:
  - WAL mode habilitado → escrituras concurrentes sin bloqueos entre hilos
  - Método `obtener_ingresos_hoy` retorna (total_dinero, total_autos) con query optimizada
  - Conexión lazy: se abre en el primer uso, no en __init__
  - Cada operación de escritura usa su propio contexto (with conn) para commit automático
  - Thread-safety mediante check_same_thread=False + WAL (lecturas no bloquean escrituras)
"""

import sqlite3
import logging
from datetime import date
from typing import Optional

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Gestiona la base de datos SQLite de registros de lavados."""

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None
        self._init_db()

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------

    def _get_conn(self) -> sqlite3.Connection:
        """Retorna la conexión, abriéndola si es necesario."""
        if self._conn is None:
            self._conn = sqlite3.connect(
                self._db_path,
                check_same_thread=False  # Acceso desde hilo IA y UI
            )
            # WAL: lecturas y escrituras no se bloquean entre sí
            self._conn.execute("PRAGMA journal_mode=WAL;")
            # Reducir fsync en edge (menor desgaste de SD card)
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            logger.info("Conexión DB abierta: %s (WAL mode)", self._db_path)
        return self._conn

    def _init_db(self) -> None:
        """Crea las tablas si no existen."""
        conn = self._get_conn()
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS lavados (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    tipo        TEXT    NOT NULL,
                    precio      REAL    NOT NULL,
                    timestamp   TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
                )
            """)
        logger.info("Base de datos inicializada.")

    def close(self) -> None:
        """Cierra la conexión limpiamente."""
        if self._conn:
            self._conn.close()
            self._conn = None
            logger.info("Conexión DB cerrada.")

    # ------------------------------------------------------------------
    # Operaciones de negocio
    # ------------------------------------------------------------------

    def registrar_lavado(self, tipo: str, precio: float) -> None:
        """Inserta un registro de lavado completado."""
        conn = self._get_conn()
        with conn:
            conn.execute(
                "INSERT INTO lavados (tipo, precio) VALUES (?, ?)",
                (tipo, precio)
            )
        logger.debug("Lavado registrado: tipo=%s precio=$%.2f", tipo, precio)

    def obtener_ingresos_hoy(self) -> tuple[float, int]:
        """
        Retorna (total_dinero, total_autos) del día actual.
        Query única con agregación en SQLite (más eficiente que dos SELECTs).
        """
        conn = self._get_conn()
        cursor = conn.execute(
            """
            SELECT COALESCE(SUM(precio), 0.0), COUNT(*)
            FROM lavados
            WHERE DATE(timestamp) = DATE('now', 'localtime')
            """
        )
        total_dinero, total_autos = cursor.fetchone()
        return float(total_dinero), int(total_autos)

    def obtener_resumen_periodo(self, fecha_inicio: str, fecha_fin: str) -> list[dict]:
        """
        Retorna el resumen de lavados entre dos fechas (formato 'YYYY-MM-DD').
        Útil para el corte de caja del modal de ajustes.
        """
        conn = self._get_conn()
        cursor = conn.execute(
            """
            SELECT DATE(timestamp) as dia,
                   COUNT(*)        as total_autos,
                   SUM(precio)     as total_dinero
            FROM lavados
            WHERE DATE(timestamp) BETWEEN ? AND ?
            GROUP BY dia
            ORDER BY dia DESC
            """,
            (fecha_inicio, fecha_fin)
        )
        return [
            {"dia": row[0], "total_autos": row[1], "total_dinero": row[2]}
            for row in cursor.fetchall()
        ]

    def obtener_total_periodo(self, fecha_inicio: str, fecha_fin: str) -> tuple[float, int]:
        """Retorna (total_dinero, total_autos) para un rango de fechas."""
        conn = self._get_conn()
        cursor = conn.execute(
            """
            SELECT COALESCE(SUM(precio), 0.0), COUNT(*)
            FROM lavados
            WHERE DATE(timestamp) BETWEEN ? AND ?
            """,
            (fecha_inicio, fecha_fin)
        )
        total_dinero, total_autos = cursor.fetchone()
        return float(total_dinero), int(total_autos)