"""Android process-restart durability probe for app-private SQLite security stores."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3
import uuid

PENDING_RESTART = "PENDING_RESTART"
PERSISTENCE_PASS = "PASS"


def _table_fingerprint(database: Path, table: str, order_by: str) -> str:
    with sqlite3.connect(database, timeout=10) as connection:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if exists is None:
            raise RuntimeError(f"Falta la tabla persistida: {table}.")
        rows = connection.execute(f"SELECT * FROM {table} ORDER BY {order_by}").fetchall()
    if not rows:
        raise RuntimeError(f"La tabla {table} no contiene registros persistidos.")
    payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def check_android_persistence(private_data_dir: str | Path, *, process_id: str) -> str:
    """PASS only when a new process sees exactly the same pre-restart security rows."""
    if not isinstance(process_id, str) or not process_id or len(process_id) > 128:
        raise ValueError("process_id debe ser un identificador no vacío de máximo 128 caracteres.")

    root = Path(private_data_dir) / "trading-inteligente" / "compatibility"
    root.mkdir(parents=True, exist_ok=True)
    marker_db = root / "process-restart.sqlite3"
    trusted_db = root / "trusted-keys.sqlite3"
    replay_db = root / "replay.sqlite3"
    if not trusted_db.is_file() or not replay_db.is_file():
        raise RuntimeError("Faltan los almacenes SQLite de seguridad.")

    trusted_hash = _table_fingerprint(trusted_db, "trusted_ed25519_keys", "key_id")
    replay_hash = _table_fingerprint(
        replay_db, "authenticated_source_receipts", "manifest_id, ingestion_id"
    )
    with sqlite3.connect(marker_db, timeout=10) as connection:
        connection.execute("PRAGMA busy_timeout=10000")
        connection.execute(
            """CREATE TABLE IF NOT EXISTS process_restart_probe (
                singleton_id INTEGER PRIMARY KEY CHECK(singleton_id=1),
                process_id TEXT NOT NULL,
                challenge TEXT NOT NULL,
                trusted_fingerprint TEXT,
                replay_fingerprint TEXT
            )"""
        )
        columns = {row[1] for row in connection.execute("PRAGMA table_info(process_restart_probe)")}
        # Upgrade markers created by the previous probe. They have no trusted
        # baseline, so they must require one fresh restart before PASS.
        for name in ("trusted_fingerprint", "replay_fingerprint"):
            if name not in columns:
                connection.execute(f"ALTER TABLE process_restart_probe ADD COLUMN {name} TEXT")
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            """SELECT process_id, challenge, trusted_fingerprint, replay_fingerprint
               FROM process_restart_probe WHERE singleton_id=1"""
        ).fetchone()
        if row is None:
            connection.execute(
                """INSERT INTO process_restart_probe
                   (singleton_id, process_id, challenge, trusted_fingerprint, replay_fingerprint)
                   VALUES (1, ?, ?, ?, ?)""",
                (process_id, uuid.uuid4().hex, trusted_hash, replay_hash),
            )
            connection.commit()
            return PENDING_RESTART

        previous_process, challenge, previous_trusted, previous_replay = row
        if not challenge or not previous_trusted or not previous_replay:
            connection.execute(
                """UPDATE process_restart_probe
                   SET process_id=?, challenge=?, trusted_fingerprint=?, replay_fingerprint=?
                   WHERE singleton_id=1""",
                (process_id, uuid.uuid4().hex, trusted_hash, replay_hash),
            )
            connection.commit()
            return PENDING_RESTART
        if trusted_hash != previous_trusted or replay_hash != previous_replay:
            connection.rollback()
            raise RuntimeError(
                "Los registros de claves o anti-repetición cambiaron desde la última ejecución."
            )
        if previous_process == process_id:
            connection.commit()
            return PENDING_RESTART

        connection.execute(
            "UPDATE process_restart_probe SET process_id=?, challenge=? WHERE singleton_id=1",
            (process_id, uuid.uuid4().hex),
        )
        connection.commit()
        return PERSISTENCE_PASS
