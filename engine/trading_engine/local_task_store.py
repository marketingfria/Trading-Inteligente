"""Persistent registry for interruptible local Android PAPER background work.

This registry records analysis/download task progress only. It never creates
orders, reservations, fills, positions, or authorizes exchange execution.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from trading_engine.android_database import connect_local_database

_ALLOWED_TASK_TYPES = {
    "MARKET_SCAN", "OHLCV_DOWNLOAD", "TECHNICAL_ANALYSIS",
    "PAPER_EVALUATION", "DIAGNOSTIC",
}

class LocalTaskError(RuntimeError):
    """Base error for local task registry operations."""


class LocalTaskNotFoundError(LocalTaskError):
    pass


class LocalTaskStateError(LocalTaskError):
    pass


class LocalTaskConflictError(LocalTaskError):
    pass


@dataclass(frozen=True, slots=True)
class LocalTask:
    task_id: str
    task_type: str
    status: str
    idempotency_key: str
    checkpoint: dict
    attempt_count: int
    last_error_code: str | None
    execution_authorized: bool
    created_at: str
    updated_at: str
    started_at: str | None
    finished_at: str | None


def _now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def _json_object(value: dict | None) -> str:
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise TypeError("El checkpoint debe ser un objeto JSON.")
    rendered = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    if len(rendered) > 16384:
        raise ValueError("El checkpoint supera el límite de 16 KiB.")
    return rendered


class SQLiteLocalTaskStore:
    """Atomic, durable task state with an append-only event history."""

    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)
        if self.database_path != ":memory:":
            path = Path(self.database_path).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            self.database_path = str(path)
        connection = self._connect()
        connection.close()

    def _connect(self) -> sqlite3.Connection:
        return connect_local_database(self.database_path, timeout_seconds=15.0)

    @staticmethod
    def _load(connection: sqlite3.Connection, task_id: str) -> LocalTask:
        row = connection.execute(
            "SELECT * FROM paper_local_tasks WHERE task_id=?", (task_id,)
        ).fetchone()
        if row is None:
            raise LocalTaskNotFoundError("No existe la tarea local solicitada.")
        try:
            checkpoint = json.loads(row["checkpoint_json"])
        except (TypeError, ValueError) as exc:
            raise LocalTaskConflictError("El checkpoint persistido no es JSON válido.") from exc
        if not isinstance(checkpoint, dict) or row["execution_authorized"] != 0:
            raise LocalTaskConflictError("La tarea persistida viola las invariantes de seguridad.")
        return LocalTask(
            task_id=row["task_id"],
            task_type=row["task_type"],
            status=row["status"],
            idempotency_key=row["idempotency_key"],
            checkpoint=checkpoint,
            attempt_count=row["attempt_count"],
            last_error_code=row["last_error_code"],
            execution_authorized=False,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
        )

    @staticmethod
    def _event(
        connection: sqlite3.Connection,
        *,
        task_id: str,
        event_type: str,
        from_status: str | None,
        to_status: str,
        details: dict | None = None,
    ) -> None:
        now = _now()
        connection.execute(
            """INSERT INTO paper_local_task_events
            (event_id, task_id, event_type, from_status, to_status,
             idempotency_key, details_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                str(uuid4()), task_id, event_type, from_status, to_status,
                f"task-event:{uuid4()}", _json_object(details), now,
            ),
        )

    def create_task(self, task_type: str, *, idempotency_key: str) -> LocalTask:
        if task_type not in _ALLOWED_TASK_TYPES:
            raise ValueError("Tipo de tarea no permitido.")
        if not isinstance(idempotency_key, str) or not 8 <= len(idempotency_key) <= 128:
            raise ValueError("La clave idempotente debe tener entre 8 y 128 caracteres.")
        now = _now()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT task_id, task_type FROM paper_local_tasks WHERE idempotency_key=?",
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                if existing["task_type"] != task_type:
                    raise LocalTaskConflictError("La clave idempotente pertenece a otra tarea.")
                result = self._load(connection, existing["task_id"])
                connection.commit()
                return result
            task_id = str(uuid4())
            connection.execute(
                """INSERT INTO paper_local_tasks
                (task_id, task_type, status, idempotency_key, checkpoint_json,
                 attempt_count, execution_authorized, created_at, updated_at)
                VALUES (?, ?, 'PENDING', ?, '{}', 0, 0, ?, ?)""",
                (task_id, task_type, idempotency_key, now, now),
            )
            self._event(
                connection, task_id=task_id, event_type="CREATED",
                from_status=None, to_status="PENDING",
            )
            result = self._load(connection, task_id)
            connection.commit()
            return result
        except sqlite3.IntegrityError as exc:
            connection.rollback()
            raise LocalTaskConflictError("Conflicto de integridad al crear la tarea.") from exc
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def start_task(self, task_id: str) -> LocalTask:
        return self._transition_to_running(task_id, expected="PENDING", event_type="STARTED")

    def resume_task(self, task_id: str, *, revalidated: bool) -> LocalTask:
        if revalidated is not True:
            raise LocalTaskStateError(
                "Una tarea interrumpida requiere revalidación explícita antes de reanudarse."
            )
        return self._transition_to_running(
            task_id, expected="INTERRUPTED", event_type="RESUMED"
        )

    def _transition_to_running(
        self, task_id: str, *, expected: str, event_type: str
    ) -> LocalTask:
        now = _now()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            task = self._load(connection, task_id)
            if task.status != expected:
                raise LocalTaskStateError(f"No se puede iniciar una tarea en estado {task.status}.")
            connection.execute(
                """UPDATE paper_local_tasks
                SET status='RUNNING', attempt_count=attempt_count+1,
                    started_at=?, updated_at=?, finished_at=NULL, last_error_code=NULL
                WHERE task_id=? AND status=?""",
                (now, now, task_id, expected),
            )
            if connection.execute("SELECT changes()").fetchone()[0] != 1:
                raise LocalTaskStateError("La tarea cambió; el inicio fue bloqueado.")
            self._event(
                connection, task_id=task_id, event_type=event_type,
                from_status=expected, to_status="RUNNING",
            )
            result = self._load(connection, task_id)
            connection.commit()
            return result
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def save_checkpoint(self, task_id: str, checkpoint: dict) -> LocalTask:
        rendered = _json_object(checkpoint)
        now = _now()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            task = self._load(connection, task_id)
            if task.status != "RUNNING":
                raise LocalTaskStateError("Solo una tarea RUNNING puede guardar checkpoints.")
            connection.execute(
                """UPDATE paper_local_tasks SET checkpoint_json=?, updated_at=?
                WHERE task_id=? AND status='RUNNING'""",
                (rendered, now, task_id),
            )
            self._event(
                connection, task_id=task_id, event_type="CHECKPOINT",
                from_status="RUNNING", to_status="RUNNING",
                details={"checkpoint_keys": sorted(str(key) for key in checkpoint)},
            )
            result = self._load(connection, task_id)
            connection.commit()
            return result
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def complete_task(self, task_id: str) -> LocalTask:
        task = self.get_task(task_id)
        if task.status != "RUNNING":
            raise LocalTaskStateError("Solo una tarea RUNNING puede completarse.")
        return self._finish(task_id, status="COMPLETED", event_type="COMPLETED", allowed_from={"RUNNING"})

    def complete_with_result(self, task_id: str, persist_result):
        """Atomically persist a task result and mark its task COMPLETED."""
        now = _now()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            current = self._load(connection, task_id)
            if current.status != "RUNNING":
                raise LocalTaskStateError(
                    f"No se puede guardar el resultado de una tarea en estado {current.status}."
                )
            result = persist_result(connection)
            connection.execute(
                """UPDATE paper_local_tasks
                SET status='COMPLETED', last_error_code=NULL, updated_at=?, finished_at=?
                WHERE task_id=? AND status='RUNNING'""",
                (now, now, task_id),
            )
            if connection.execute("SELECT changes()").fetchone()[0] != 1:
                raise LocalTaskStateError("La tarea cambió durante el guardado del resultado.")
            self._event(
                connection, task_id=task_id, event_type="COMPLETED",
                from_status="RUNNING", to_status="COMPLETED",
                details={"result_persisted": True},
            )
            completed = self._load(connection, task_id)
            connection.commit()
            return result, completed
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def fail_task(self, task_id: str, *, error_code: str) -> LocalTask:
        if not isinstance(error_code, str) or not 1 <= len(error_code) <= 128:
            raise ValueError("error_code debe contener entre 1 y 128 caracteres.")
        return self._finish(
            task_id, status="FAILED", event_type="FAILED", error_code=error_code
        )

    def cancel_task(self, task_id: str) -> LocalTask:
        return self._finish(task_id, status="CANCELLED", event_type="CANCELLED")

    def _finish(
        self, task_id: str, *, status: str, event_type: str,
        error_code: str | None = None,
        allowed_from: set[str] | None = None,
    ) -> LocalTask:
        now = _now()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            task = self._load(connection, task_id)
            permitted = allowed_from or {"PENDING", "RUNNING", "INTERRUPTED"}
            if task.status not in permitted:
                raise LocalTaskStateError(f"No se permite finalizar una tarea en estado {task.status}.")
            connection.execute(
                """UPDATE paper_local_tasks
                SET status=?, last_error_code=?, updated_at=?, finished_at=?
                WHERE task_id=?""",
                (status, error_code, now, now, task_id),
            )
            self._event(
                connection, task_id=task_id, event_type=event_type,
                from_status=task.status, to_status=status,
                details={"error_code": error_code} if error_code else None,
            )
            result = self._load(connection, task_id)
            connection.commit()
            return result
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def recover_interrupted_tasks(self) -> tuple[LocalTask, ...]:
        """Mark orphaned RUNNING tasks INTERRUPTED; never restart them."""
        now = _now()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                """SELECT task_id, status FROM paper_local_tasks
                WHERE status IN ('PENDING', 'RUNNING') ORDER BY created_at"""
            ).fetchall()
            recovered: list[LocalTask] = []
            for row in rows:
                task_id = row["task_id"]
                previous_status = row["status"]
                connection.execute(
                    """UPDATE paper_local_tasks SET status='INTERRUPTED', updated_at=?
                    WHERE task_id=? AND status IN ('PENDING', 'RUNNING')""",
                    (now, task_id),
                )
                if connection.execute("SELECT changes()").fetchone()[0] == 1:
                    self._event(
                        connection, task_id=task_id, event_type="INTERRUPTED",
                        from_status=previous_status, to_status="INTERRUPTED",
                        details={"reason": "PROCESS_RESTART"},
                    )
                    recovered.append(self._load(connection, task_id))
            connection.commit()
            return tuple(recovered)
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def get_task(self, task_id: str) -> LocalTask:
        connection = self._connect()
        try:
            return self._load(connection, task_id)
        finally:
            connection.close()

    def list_tasks(self) -> tuple[LocalTask, ...]:
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT task_id FROM paper_local_tasks ORDER BY created_at, task_id"
            ).fetchall()
            return tuple(self._load(connection, row["task_id"]) for row in rows)
        finally:
            connection.close()

    def events(self, task_id: str) -> tuple[dict, ...]:
        connection = self._connect()
        try:
            if connection.execute(
                "SELECT 1 FROM paper_local_tasks WHERE task_id=?", (task_id,)
            ).fetchone() is None:
                raise LocalTaskNotFoundError("No existe la tarea local solicitada.")
            rows = connection.execute(
                """SELECT event_type, from_status, to_status, details_json, created_at
                FROM paper_local_task_events WHERE task_id=?
                ORDER BY rowid""",
                (task_id,),
            ).fetchall()
            return tuple({
                "event_type": row["event_type"],
                "from_status": row["from_status"],
                "to_status": row["to_status"],
                "details": json.loads(row["details_json"]),
                "created_at": row["created_at"],
            } for row in rows)
        finally:
            connection.close()
