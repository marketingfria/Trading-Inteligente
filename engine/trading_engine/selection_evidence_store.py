"""Independent, immutable SQLite persistence for SelectionEvidence.

This store persists development-selection provenance only. It never accepts
HoldoutSet objects or holdout data and does not execute or authorize trading.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
import sqlite3

from .selection_evidence import (
    SelectionEvidence,
    SelectionEvidenceError,
    deserialize_selection_evidence,
    serialize_selection_evidence,
)
from .validation import WalkForwardPlan


_MAX_DOCUMENT_BYTES = 8_000_000
_SCHEMA_VERSION = 1
_APPLICATION_ID = 0x54495345  # ASCII "TISE"
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")

_EVIDENCE_TABLE_SQL = """
CREATE TABLE selection_evidence (
    evidence_sha256 TEXT PRIMARY KEY NOT NULL
        CHECK (length(evidence_sha256) = 64 AND evidence_sha256 NOT GLOB '*[^0-9a-f]*'),
    document_sha256 TEXT NOT NULL
        CHECK (length(document_sha256) = 64 AND document_sha256 NOT GLOB '*[^0-9a-f]*'),
    schema_version INTEGER NOT NULL CHECK (schema_version = 1),
    plan_sha256 TEXT NOT NULL
        CHECK (length(plan_sha256) = 64 AND plan_sha256 NOT GLOB '*[^0-9a-f]*'),
    development_dataset_sha256 TEXT NOT NULL
        CHECK (length(development_dataset_sha256) = 64 AND development_dataset_sha256 NOT GLOB '*[^0-9a-f]*'),
    development_split_sha256 TEXT NOT NULL
        CHECK (length(development_split_sha256) = 64 AND development_split_sha256 NOT GLOB '*[^0-9a-f]*'),
    document_json TEXT NOT NULL CHECK (length(document_json) > 0),
    created_at_utc TEXT NOT NULL CHECK (length(created_at_utc) > 0)
)
"""

_MIGRATIONS_TABLE_SQL = """
CREATE TABLE selection_evidence_schema_migrations (
    version INTEGER PRIMARY KEY NOT NULL CHECK (version > 0),
    name TEXT NOT NULL,
    checksum TEXT NOT NULL
        CHECK (length(checksum) = 64 AND checksum NOT GLOB '*[^0-9a-f]*'),
    applied_at_utc TEXT NOT NULL
)
"""

_NO_UPDATE_TRIGGER_SQL = """
CREATE TRIGGER selection_evidence_no_update
BEFORE UPDATE ON selection_evidence
BEGIN
    SELECT RAISE(ABORT, 'selection evidence is immutable');
END
"""

_NO_DELETE_TRIGGER_SQL = """
CREATE TRIGGER selection_evidence_no_delete
BEFORE DELETE ON selection_evidence
BEGIN
    SELECT RAISE(ABORT, 'selection evidence is immutable');
END
"""

_MIGRATIONS_NO_UPDATE_TRIGGER_SQL = """
CREATE TRIGGER selection_evidence_migrations_no_update
BEFORE UPDATE ON selection_evidence_schema_migrations
BEGIN
    SELECT RAISE(ABORT, 'migration history is immutable');
END
"""

_MIGRATIONS_NO_DELETE_TRIGGER_SQL = """
CREATE TRIGGER selection_evidence_migrations_no_delete
BEFORE DELETE ON selection_evidence_schema_migrations
BEGIN
    SELECT RAISE(ABORT, 'migration history is immutable');
END
"""

_MIGRATION_NAME = "create_immutable_selection_evidence_store_v1"
_MIGRATION_CHECKSUM = hashlib.sha256(
    (
        _EVIDENCE_TABLE_SQL + _MIGRATIONS_TABLE_SQL
        + _NO_UPDATE_TRIGGER_SQL + _NO_DELETE_TRIGGER_SQL
        + _MIGRATIONS_NO_UPDATE_TRIGGER_SQL + _MIGRATIONS_NO_DELETE_TRIGGER_SQL
    ).encode("utf-8")
).hexdigest()


class SelectionEvidenceStoreError(RuntimeError):
    """Base error for the independent SelectionEvidence store."""


class SelectionEvidenceNotFoundError(SelectionEvidenceStoreError):
    """The requested evidence identifier is not present."""


class SelectionEvidenceConflictError(SelectionEvidenceStoreError):
    """An existing evidence identifier is associated with different content."""


class SelectionEvidenceIntegrityError(SelectionEvidenceStoreError):
    """Stored evidence, metadata, or the database schema failed verification."""


class SQLiteSelectionEvidenceStore:
    """Persist and recover canonical SelectionEvidence documents in SQLite.

    Each method opens its own connection. The database is independent from the
    Android PAPER database and uses SQLite's rollback journal (not WAL).
    """

    def __init__(self, database_path: str | Path, *, timeout_seconds: float = 10.0):
        raw_path = str(database_path)
        if not raw_path or raw_path == ":memory:":
            raise ValueError("database_path debe ser una ruta SQLite persistente.")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds debe ser positivo.")
        self._path = Path(raw_path).expanduser()
        self._timeout_seconds = float(timeout_seconds)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @staticmethod
    def _utc_now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")

    @staticmethod
    def _validate_hash(value: str) -> None:
        if not isinstance(value, str) or not _SHA256.fullmatch(value):
            raise ValueError("evidence_sha256 debe ser SHA-256 hexadecimal en minúsculas.")

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            str(self._path),
            timeout=self._timeout_seconds,
            isolation_level=None,
        )
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute(f"PRAGMA busy_timeout = {int(self._timeout_seconds * 1000)}")
            connection.execute("PRAGMA synchronous = FULL")
            return connection
        except Exception:
            connection.close()
            raise

    @staticmethod
    def _verify_integrity(connection: sqlite3.Connection) -> None:
        rows = connection.execute("PRAGMA quick_check").fetchall()
        if len(rows) != 1 or rows[0][0] != "ok":
            raise SelectionEvidenceIntegrityError("SQLite quick_check detectó corrupción.")

    def _initialize(self) -> None:
        connection = self._connect()
        try:
            app_id = int(connection.execute("PRAGMA application_id").fetchone()[0])
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            objects = connection.execute(
                "SELECT type, name FROM sqlite_master "
                "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
            ).fetchall()

            if app_id == 0 and version == 0 and not objects:
                connection.execute("BEGIN EXCLUSIVE")
                try:
                    # Re-check after acquiring the exclusive lock: another process
                    # may have initialized the empty database while this one waited.
                    locked_app_id = int(connection.execute("PRAGMA application_id").fetchone()[0])
                    locked_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                    locked_objects = connection.execute(
                        "SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
                    ).fetchall()
                    if locked_app_id == 0 and locked_version == 0 and not locked_objects:
                        connection.execute(_EVIDENCE_TABLE_SQL)
                        connection.execute(_MIGRATIONS_TABLE_SQL)
                        connection.execute(_NO_UPDATE_TRIGGER_SQL)
                        connection.execute(_NO_DELETE_TRIGGER_SQL)
                        connection.execute(_MIGRATIONS_NO_UPDATE_TRIGGER_SQL)
                        connection.execute(_MIGRATIONS_NO_DELETE_TRIGGER_SQL)
                        connection.execute(
                            "INSERT INTO selection_evidence_schema_migrations "
                            "(version, name, checksum, applied_at_utc) VALUES (?, ?, ?, ?)",
                            (_SCHEMA_VERSION, _MIGRATION_NAME, _MIGRATION_CHECKSUM, self._utc_now()),
                        )
                        connection.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
                        connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
                        connection.commit()
                    else:
                        connection.rollback()
                except Exception:
                    if connection.in_transaction:
                        connection.rollback()
                    raise
            self._verify_schema(connection)
            self._verify_integrity(connection)
        except SelectionEvidenceStoreError:
            raise
        except sqlite3.Error as exc:
            raise SelectionEvidenceIntegrityError(f"No se pudo inicializar el almacén SQLite: {exc}") from exc
        finally:
            connection.close()

    @staticmethod
    def _verify_schema(connection: sqlite3.Connection) -> None:
        app_id = int(connection.execute("PRAGMA application_id").fetchone()[0])
        version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        if app_id != _APPLICATION_ID or version != _SCHEMA_VERSION:
            raise SelectionEvidenceIntegrityError("La base pertenece a otro almacén o versión no compatible.")

        expected_sql = {
            ("table", "selection_evidence"): _EVIDENCE_TABLE_SQL,
            ("table", "selection_evidence_schema_migrations"): _MIGRATIONS_TABLE_SQL,
            ("trigger", "selection_evidence_no_update"): _NO_UPDATE_TRIGGER_SQL,
            ("trigger", "selection_evidence_no_delete"): _NO_DELETE_TRIGGER_SQL,
            ("trigger", "selection_evidence_migrations_no_update"): _MIGRATIONS_NO_UPDATE_TRIGGER_SQL,
            ("trigger", "selection_evidence_migrations_no_delete"): _MIGRATIONS_NO_DELETE_TRIGGER_SQL,
        }
        actual_sql = {
            (row["type"], row["name"]): row["sql"]
            for row in connection.execute(
                "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
            )
        }
        normalize_sql = lambda sql: " ".join(sql.split())
        if set(actual_sql) != set(expected_sql) or any(
            normalize_sql(actual_sql[key]) != normalize_sql(expected_sql[key])
            for key in expected_sql
        ):
            raise SelectionEvidenceIntegrityError("El esquema SQLite contiene objetos inesperados o DDL alterado.")

        columns = tuple(
            row["name"] for row in connection.execute("PRAGMA table_info(selection_evidence)")
        )
        expected_columns = (
            "evidence_sha256", "document_sha256", "schema_version", "plan_sha256",
            "development_dataset_sha256", "development_split_sha256", "document_json",
            "created_at_utc",
        )
        if columns != expected_columns:
            raise SelectionEvidenceIntegrityError("La estructura de selection_evidence no coincide.")

        history = connection.execute(
            "SELECT version, name, checksum FROM selection_evidence_schema_migrations ORDER BY version"
        ).fetchall()
        if len(history) != 1 or (
            int(history[0]["version"]), history[0]["name"], history[0]["checksum"]
        ) != (_SCHEMA_VERSION, _MIGRATION_NAME, _MIGRATION_CHECKSUM):
            raise SelectionEvidenceIntegrityError("El historial/checksum del esquema no coincide.")

    def save(
        self,
        evidence: SelectionEvidence,
        plan: WalkForwardPlan,
        *,
        development_split_sha256: str,
    ) -> str:
        """Validate and save evidence; an identical repeat is idempotent."""
        document = serialize_selection_evidence(
            evidence, plan, development_split_sha256=development_split_sha256
        )
        document_bytes = document.encode("utf-8")
        if len(document_bytes) > _MAX_DOCUMENT_BYTES:
            raise SelectionEvidenceStoreError("El documento supera el límite de 8 MB UTF-8.")
        document_hash = hashlib.sha256(document_bytes).hexdigest()
        evidence_hash = evidence.evidence_sha256
        self._validate_hash(evidence_hash)
        metadata = (
            evidence.plan_sha256,
            evidence.development_dataset_sha256,
            evidence.development_split_sha256,
        )
        if metadata != (
            plan.plan_sha256, plan.source_dataset_sha256, development_split_sha256
        ):
            raise SelectionEvidenceIntegrityError("La evidencia no está vinculada al plan/split proporcionado.")

        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT document_sha256, plan_sha256, development_dataset_sha256, "
                "development_split_sha256, document_json "
                "FROM selection_evidence WHERE evidence_sha256 = ?",
                (evidence_hash,),
            ).fetchone()
            if existing is not None:
                same = (
                    existing["document_sha256"] == document_hash
                    and existing["document_json"] == document
                    and existing["plan_sha256"] == metadata[0]
                    and existing["development_dataset_sha256"] == metadata[1]
                    and existing["development_split_sha256"] == metadata[2]
                )
                connection.rollback()
                if not same:
                    raise SelectionEvidenceConflictError(
                        "El identificador de evidencia ya existe con contenido o metadatos distintos."
                    )
                return evidence_hash

            connection.execute(
                "INSERT INTO selection_evidence "
                "(evidence_sha256, document_sha256, schema_version, plan_sha256, "
                "development_dataset_sha256, development_split_sha256, document_json, created_at_utc) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    evidence_hash, document_hash, _SCHEMA_VERSION, metadata[0],
                    metadata[1], metadata[2], document, self._utc_now(),
                ),
            )
            connection.commit()
            return evidence_hash
        except SelectionEvidenceStoreError:
            if connection.in_transaction:
                connection.rollback()
            raise
        except sqlite3.Error as exc:
            if connection.in_transaction:
                connection.rollback()
            raise SelectionEvidenceStoreError(f"No se pudo guardar la evidencia: {exc}") from exc
        finally:
            connection.close()

    def load(
        self,
        evidence_sha256: str,
        plan: WalkForwardPlan,
        *,
        development_split_sha256: str,
    ) -> SelectionEvidence:
        """Verify stored bytes, reconstruct the document, and revalidate its plan."""
        self._validate_hash(evidence_sha256)
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT evidence_sha256, document_sha256, schema_version, plan_sha256, "
                "development_dataset_sha256, development_split_sha256, document_json "
                "FROM selection_evidence WHERE evidence_sha256 = ?",
                (evidence_sha256,),
            ).fetchone()
        except sqlite3.Error as exc:
            raise SelectionEvidenceIntegrityError(f"No se pudo leer la evidencia: {exc}") from exc
        finally:
            connection.close()

        if row is None:
            raise SelectionEvidenceNotFoundError("No existe la evidencia solicitada.")
        document = row["document_json"]
        if not isinstance(document, str):
            raise SelectionEvidenceIntegrityError("El documento almacenado no es texto.")
        document_bytes = document.encode("utf-8")
        if len(document_bytes) > _MAX_DOCUMENT_BYTES:
            raise SelectionEvidenceIntegrityError("El documento almacenado supera el límite de 8 MB UTF-8.")
        if hashlib.sha256(document_bytes).hexdigest() != row["document_sha256"]:
            raise SelectionEvidenceIntegrityError("El SHA-256 del documento almacenado no coincide.")
        if int(row["schema_version"]) != _SCHEMA_VERSION:
            raise SelectionEvidenceIntegrityError("La versión del documento almacenado no es compatible.")

        try:
            restored = deserialize_selection_evidence(
                document, plan, development_split_sha256=development_split_sha256
            )
        except SelectionEvidenceError as exc:
            raise SelectionEvidenceIntegrityError(
                "La evidencia no supera la reconstrucción o validación del plan/split."
            ) from exc

        expected_metadata = (
            evidence_sha256,
            plan.plan_sha256,
            plan.source_dataset_sha256,
            development_split_sha256,
        )
        stored_metadata = (
            row["evidence_sha256"], row["plan_sha256"],
            row["development_dataset_sha256"], row["development_split_sha256"],
        )
        restored_metadata = (
            restored.evidence_sha256, restored.plan_sha256,
            restored.development_dataset_sha256, restored.development_split_sha256,
        )
        if stored_metadata != expected_metadata or restored_metadata != expected_metadata:
            raise SelectionEvidenceIntegrityError("Los metadatos de la fila no coinciden con la evidencia reconstruida.")
        return restored

    def exists(self, evidence_sha256: str) -> bool:
        """Return identifier presence only; this deliberately does not verify integrity."""
        self._validate_hash(evidence_sha256)
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT 1 FROM selection_evidence WHERE evidence_sha256 = ?",
                (evidence_sha256,),
            ).fetchone()
            return row is not None
        except sqlite3.Error as exc:
            raise SelectionEvidenceStoreError(f"No se pudo consultar la evidencia: {exc}") from exc
        finally:
            connection.close()
