"""Android process-restart durability probe for the app-private SQLite stores."""
from __future__ import annotations

from pathlib import Path
import sqlite3
import uuid


PENDING_RESTART = "PENDING_RESTART"
PERSISTENCE_PASS = "PASS"


def check_android_persistence(
    private_data_dir: str | Path,
    *,
    process_id: str,
) -> str:
    """Return PASS only after a different app process observes prior durable data.

    The caller must seed the trusted-key and replay registries before the first
    call. A process-local UUID distinguishes an actual app-process restart from
    closing and reopening SQLite connections in the same process.
    """
    if not isinstance(process_id, str) or not process_id or len(process_id) > 128:
        raise ValueError("process_id debe ser un identificador no vacío de máximo 128 caracteres.")

    root = Path(private_data_dir) / "trading-inteligente" / "compatibility"
    root.mkdir(parents=True, exist_ok=True)
    marker_db = root / "process-restart.sqlite3"
    trusted_db = root / "trusted-keys.sqlite3"
    replay_db = root / "replay.sqlite3"

    if not trusted_db.is_file() or not replay_db.is_file():
        raise RuntimeError("Faltan los almacenes SQLite de seguridad para comprobar persistencia.")

    # A file may exist while its schema is absent (for example, an empty or
    # truncated database). Treat that as missing durable security state rather
    # than leaking an OperationalError or silently creating security tables.
    with sqlite3.connect(trusted_db, timeout=10) as connection:
        trusted_table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            ("trusted_ed25519_keys",),
        ).fetchone()
        if trusted_table is None:
            raise RuntimeError("El almacén de claves no contiene registros persistidos.")
        trusted_count = connection.execute(
            "SELECT COUNT(*) FROM trusted_ed25519_keys WHERE status = 'active'"
        ).fetchone()[0]
    with sqlite3.connect(replay_db, timeout=10) as connection:
        replay_table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            ("authenticated_source_receipts",),
        ).fetchone()
        if replay_table is None:
            raise RuntimeError("El almacén anti-repetición no contiene registros persistidos.")
        replay_count = connection.execute(
            "SELECT COUNT(*) FROM authenticated_source_receipts"
        ).fetchone()[0]
    if trusted_count < 1 or replay_count < 1:
        raise RuntimeError("Los almacenes de claves o anti-repetición no contienen registros persistidos.")

    with sqlite3.connect(marker_db, timeout=10) as connection:
        connection.execute("PRAGMA busy_timeout = 10000")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS process_restart_probe (
                singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
                process_id TEXT NOT NULL,
                challenge TEXT NOT NULL
            )
            """
        )
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT process_id, challenge FROM process_restart_probe WHERE singleton_id = 1"
        ).fetchone()

        if row is None:
            connection.execute(
                "INSERT INTO process_restart_probe(singleton_id, process_id, challenge) VALUES (1, ?, ?)",
                (process_id, uuid.uuid4().hex),
            )
            connection.commit()
            return PENDING_RESTART

        previous_process_id, challenge = row
        if not challenge or previous_process_id == process_id:
            connection.commit()
            return PENDING_RESTART

        # A different process has opened the app-private files and found the
        # marker plus existing records in both security registries.
        connection.execute(
            "UPDATE process_restart_probe SET process_id = ?, challenge = ? WHERE singleton_id = 1",
            (process_id, uuid.uuid4().hex),
        )
        connection.commit()
        return PERSISTENCE_PASS
