"""Verified export and atomic restore for the Android-local PAPER SQLite database.

Backups are ZIP containers with a SQLite-consistent database image and a
SHA-256 manifest. The database image is produced with SQLite's backup API,
which includes committed WAL contents without copying live -wal/-shm files.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, BadZipFile

from trading_engine.android_database import (
    MIGRATIONS,
    LocalDatabaseError,
    connect_local_database,
    verify_database_integrity,
)

BACKUP_FORMAT_VERSION = 1
DATABASE_MEMBER = "database.sqlite3"
MANIFEST_MEMBER = "manifest.json"
MAX_DATABASE_BYTES = 512 * 1024 * 1024
MAX_MANIFEST_BYTES = 16 * 1024


class LocalBackupError(RuntimeError):
    """The local database backup is invalid or could not be safely applied."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _database_path(private_data_dir: str | Path) -> Path:
    return Path(private_data_dir).expanduser().resolve() / "trading-inteligente" / "paper-wallet.sqlite3"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _backup_sqlite(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    target = sqlite3.connect(str(destination), isolation_level=None)
    try:
        if source.exists():
            origin = sqlite3.connect(str(source), timeout=10.0, isolation_level=None)
            try:
                origin.execute("PRAGMA busy_timeout = 10000")
                origin.backup(target)
            finally:
                origin.close()
        else:
            # An untouched first launch has no DB to export. Create a valid,
            # current empty schema so the backup can be restored consistently.
            target.close()
            connection = connect_local_database(destination)
            connection.close()
            return
        verify_database_integrity(target)
        target.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        try:
            target.close()
        except sqlite3.Error:
            pass


def _validate_database(path: Path) -> int:
    try:
        connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        verify_database_integrity(connection)
        version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        if version != len(MIGRATIONS):
            raise LocalBackupError("La copia pertenece a otra versión del esquema SQLite.")
        rows = connection.execute(
            "SELECT version, name, checksum FROM paper_schema_migrations ORDER BY version"
        ).fetchall()
        expected = [(m.version, m.name, m.checksum) for m in MIGRATIONS]
        actual = [(int(row["version"]), row["name"], row["checksum"]) for row in rows]
        if actual != expected:
            raise LocalBackupError("El historial/checksum de migraciones no coincide.")
        return version
    except (sqlite3.Error, LocalDatabaseError) as exc:
        if isinstance(exc, LocalBackupError):
            raise
        raise LocalBackupError(f"La base de la copia no supera la validación: {exc}") from exc
    finally:
        try:
            connection.close()
        except (NameError, sqlite3.Error):
            pass


def export_database_backup(private_data_dir: str | Path, output_path: str | Path) -> dict[str, object]:
    """Create an atomic, integrity-checked backup at output_path."""
    database = _database_path(private_data_dir)
    output = Path(output_path).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output == database or output.name in {database.name, database.name + "-wal", database.name + "-shm"}:
        raise LocalBackupError("El destino no puede ser la base de datos activa.")

    with tempfile.TemporaryDirectory(prefix="ti-backup-") as temporary:
        root = Path(temporary)
        image = root / DATABASE_MEMBER
        archive_tmp = root / "backup.tmp"
        _backup_sqlite(database, image)
        schema_version = _validate_database(image)
        size = image.stat().st_size
        if size > MAX_DATABASE_BYTES:
            raise LocalBackupError("La base supera el tamaño máximo admitido para la copia.")
        manifest = {
            "format": "trading-inteligente-sqlite-backup",
            "format_version": BACKUP_FORMAT_VERSION,
            "created_at_utc": _utc_now(),
            "schema_version": schema_version,
            "database_size": size,
            "database_sha256": _sha256_file(image),
        }
        with ZipFile(archive_tmp, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
            archive.write(image, DATABASE_MEMBER)
            archive.writestr(MANIFEST_MEMBER, json.dumps(manifest, sort_keys=True, separators=(",", ":")))
        output_tmp = output.with_name(output.name + ".tmp")
        shutil.copyfile(archive_tmp, output_tmp)
        with output_tmp.open("rb+") as stream:
            os.fsync(stream.fileno())
        os.replace(output_tmp, output)
    return {**manifest, "backup_size": output.stat().st_size, "backup_sha256": _sha256_file(output)}


def _extract_and_validate(backup_path: Path, destination: Path) -> dict[str, object]:
    try:
        with ZipFile(backup_path, "r") as archive:
            names = archive.namelist()
            if len(names) != 2 or set(names) != {DATABASE_MEMBER, MANIFEST_MEMBER}:
                raise LocalBackupError("El archivo no contiene exactamente los dos componentes esperados.")
            infos = {item.filename: item for item in archive.infolist()}
            if infos[DATABASE_MEMBER].file_size > MAX_DATABASE_BYTES:
                raise LocalBackupError("La base incluida supera el tamaño máximo permitido.")
            if infos[MANIFEST_MEMBER].file_size > MAX_MANIFEST_BYTES:
                raise LocalBackupError("El manifiesto de la copia es demasiado grande.")
            manifest = json.loads(archive.read(MANIFEST_MEMBER).decode("utf-8"))
            if (
                manifest.get("format") != "trading-inteligente-sqlite-backup"
                or manifest.get("format_version") != BACKUP_FORMAT_VERSION
                or manifest.get("schema_version") != len(MIGRATIONS)
            ):
                raise LocalBackupError("Formato o versión de copia no compatible.")
            with archive.open(DATABASE_MEMBER) as source, destination.open("wb") as target:
                shutil.copyfileobj(source, target, length=1024 * 1024)
    except (BadZipFile, KeyError, UnicodeDecodeError, json.JSONDecodeError, OSError) as exc:
        if isinstance(exc, LocalBackupError):
            raise
        raise LocalBackupError(f"No se pudo leer el archivo de copia: {exc}") from exc

    if destination.stat().st_size != manifest.get("database_size"):
        raise LocalBackupError("El tamaño de la base no coincide con el manifiesto.")
    if _sha256_file(destination) != manifest.get("database_sha256"):
        raise LocalBackupError("El SHA-256 de la base no coincide; copia dañada o alterada.")
    _validate_database(destination)
    return manifest


def restore_database_backup(private_data_dir: str | Path, backup_path: str | Path) -> dict[str, object]:
    """Validate first, then atomically replace the local DB; rollback on failure."""
    database = _database_path(private_data_dir)
    backup = Path(backup_path).expanduser().resolve()
    if not backup.is_file():
        raise LocalBackupError("No se encontró el archivo de copia seleccionado.")
    database.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="ti-restore-", dir=str(database.parent)) as temporary:
        root = Path(temporary)
        candidate = root / DATABASE_MEMBER
        rollback = root / "rollback.sqlite3"
        manifest = _extract_and_validate(backup, candidate)

        rollback_wal = root / "rollback.sqlite3-wal"
        if database.exists():
            # Preserve the pre-restore files even if the current DB is damaged.
            # A corrupt local database must not prevent recovery from a valid backup.
            try:
                current = sqlite3.connect(str(database), timeout=10.0, isolation_level=None)
                try:
                    current.execute("PRAGMA busy_timeout = 10000")
                    current.execute("PRAGMA wal_checkpoint(FULL)")
                finally:
                    current.close()
            except sqlite3.Error:
                pass
            shutil.copy2(database, rollback)
            live_wal = Path(str(database) + "-wal")
            if live_wal.exists():
                shutil.copy2(live_wal, rollback_wal)

        wal = Path(str(database) + "-wal")
        shm = Path(str(database) + "-shm")
        try:
            if wal.exists():
                wal.unlink()
            if shm.exists():
                shm.unlink()
            os.replace(candidate, database)
            # Reopen through the standard guarded path; no strategy/runtime is started.
            checked = connect_local_database(database)
            checked.close()
        except Exception as exc:
            if rollback.exists():
                failed_wal = Path(str(database) + "-wal")
                failed_shm = Path(str(database) + "-shm")
                if failed_wal.exists():
                    failed_wal.unlink()
                if failed_shm.exists():
                    failed_shm.unlink()
                restore_tmp = database.with_name(database.name + ".rollback")
                shutil.copyfile(rollback, restore_tmp)
                os.replace(restore_tmp, database)
                if rollback_wal.exists():
                    shutil.copy2(rollback_wal, Path(str(database) + "-wal"))
            raise LocalBackupError(f"No se pudo aplicar la copia; se intentó restaurar el estado anterior: {exc}") from exc

    return {
        "status": "RESTORED",
        "schema_version": manifest["schema_version"],
        "backup_created_at_utc": manifest["created_at_utc"],
        "execution_authorized": False,
    }
