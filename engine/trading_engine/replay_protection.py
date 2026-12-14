"""Persistent single-use registry for authenticated source manifests.

The caller must verify the Ed25519 signature and dataset binding before claim().
Use a durable local path (not :memory:) and preserve the database across restarts.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import sqlite3
import os
import re
import stat
from pathlib import Path

from .source_manifest import SourceDatasetManifest, canonical_manifest_bytes


class ReplayProtectionError(RuntimeError):
    """A manifest or ingestion identity has already been consumed or conflicts."""


class ReplayStoreError(RuntimeError):
    """The persistent replay registry could not safely record a claim."""


class SQLiteReplayProtectionStore:
    """Atomic, durable, single-use registry backed by SQLite unique constraints."""

    def __init__(self, database_path: str | Path) -> None:
        raw_path = str(database_path)
        if not raw_path or raw_path == ":memory:":
            raise ValueError("El almacén anti-replay requiere una ruta SQLite persistente.")
        self.database_path = raw_path
        if raw_path != "file::memory:":
            Path(raw_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        try:
            with closing(self._connect()) as connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS authenticated_source_receipts (
                        manifest_id TEXT NOT NULL UNIQUE,
                        ingestion_id TEXT NOT NULL UNIQUE,
                        manifest_sha256 TEXT NOT NULL,
                        dataset_sha256 TEXT NOT NULL,
                        key_id TEXT NOT NULL,
                        accepted_at TEXT NOT NULL
                    )
                    """
                )
            if os.name == "posix":
                try:
                    os.chmod(
                        Path(raw_path).expanduser(),
                        stat.S_IRUSR | stat.S_IWUSR,
                    )
                except OSError as exc:
                    raise ReplayStoreError(
                        "No se pudieron restringir los permisos del registro anti-replay."
                    ) from exc
        except sqlite3.Error as exc:
            raise ReplayStoreError("No se pudo inicializar el registro anti-replay.") from exc

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=15, isolation_level=None)
        connection.execute("PRAGMA busy_timeout = 15000")
        return connection

    def claim(self, manifest: SourceDatasetManifest, *, dataset_sha256: str) -> None:
        """Atomically consume both identifiers; any reuse is rejected.

        This method deliberately does not verify signatures. Call only after the
        authenticated plan has been fully verified by the trusted-key policy.
        """
        if not isinstance(manifest, SourceDatasetManifest):
            raise ReplayStoreError("Se requiere un manifiesto de origen válido.")
        if not isinstance(dataset_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", dataset_sha256):
            raise ReplayStoreError("La huella del dataset debe ser SHA-256 hexadecimal en minúsculas.")
        signed_bytes = (
            canonical_manifest_bytes(manifest)
            + b"\x00"
            + manifest.signature_b64.encode("ascii")
        )
        manifest_sha256 = hashlib.sha256(signed_bytes).hexdigest()
        accepted_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        try:
            with closing(self._connect()) as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    connection.execute(
                        """
                        INSERT INTO authenticated_source_receipts (
                            manifest_id, ingestion_id, manifest_sha256,
                            dataset_sha256, key_id, accepted_at
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            manifest.manifest_id,
                            manifest.ingestion_id,
                            manifest_sha256,
                            dataset_sha256,
                            manifest.key_id,
                            accepted_at,
                        ),
                    )
                    connection.commit()
                except sqlite3.IntegrityError as exc:
                    row = connection.execute(
                        """
                        SELECT manifest_id, ingestion_id, manifest_sha256, dataset_sha256
                        FROM authenticated_source_receipts
                        WHERE manifest_id = ? OR ingestion_id = ?
                        """,
                        (manifest.manifest_id, manifest.ingestion_id),
                    ).fetchone()
                    connection.rollback()
                    if row and row[0] == manifest.manifest_id and row[1] == manifest.ingestion_id:
                        if row[2] == manifest_sha256 and row[3] == dataset_sha256:
                            raise ReplayProtectionError(
                                "El manifiesto y la ingestión ya fueron consumidos."
                            ) from exc
                    raise ReplayProtectionError(
                        "manifest_id o ingestion_id ya existe con otra procedencia."
                    ) from exc
        except ReplayProtectionError:
            raise
        except sqlite3.Error as exc:
            raise ReplayStoreError("No se pudo registrar el consumo anti-replay.") from exc
