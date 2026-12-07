"""Provider-neutral, fail-closed uploader contract for encrypted backup archives.

No cloud SDK, credentials, network access, decryption, or deletion is implemented here.
A concrete provider adapter must be supplied by a later, separately reviewed change.
"""
from __future__ import annotations

import hashlib
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class BackupStorageError(RuntimeError):
    """Base error for backup storage operations."""


class BackupStorageTransientError(BackupStorageError):
    """Adapter-classified temporary failure that may be retried."""


class BackupObjectAlreadyExistsError(BackupStorageError):
    """The destination exists; uploads must never overwrite it."""


class BackupIntegrityError(BackupStorageError):
    """The downloaded object does not match the local encrypted archive."""


class BackupStorageAdapter(Protocol):
    """Minimal provider adapter contract.

    put_file MUST be create-only (never overwrite an existing key). Adapters
    must document whether timeout_seconds bounds total transfer duration or
    connection/socket inactivity; callers must not assume a wall-clock deadline
    unless the adapter explicitly guarantees one. Temporary network failures
    should raise BackupStorageTransientError; permanent failures should raise
    BackupStorageError. download_file must write the exact object bytes and
    remove any partial destination it created if the transfer fails.
    """

    def put_file(self, source: Path, object_key: str, *, timeout_seconds: float) -> None:
        ...

    def download_file(self, object_key: str, destination: Path, *, timeout_seconds: float) -> None:
        ...


@dataclass(frozen=True)
class BackupUploadResult:
    object_key: str
    size_bytes: int
    sha256: str
    upload_attempts: int


def _validate_object_key(object_key: str) -> None:
    if not isinstance(object_key, str) or not object_key or len(object_key) > 512:
        raise ValueError("La clave de destino debe tener entre 1 y 512 caracteres.")
    if object_key.startswith("/") or "\\" in object_key or any(ord(c) < 32 for c in object_key):
        raise ValueError("La clave de destino contiene una ruta no permitida.")
    if any(part in {"", ".", ".."} for part in object_key.split("/")):
        raise ValueError("La clave de destino contiene segmentos no permitidos.")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def upload_encrypted_backup(
    source: str | Path,
    object_key: str,
    adapter: BackupStorageAdapter,
    *,
    timeout_seconds: float = 30.0,
    max_attempts: int = 3,
    retry_delay_seconds: float = 0.5,
    sleeper=time.sleep,
) -> BackupUploadResult:
    """Upload one .tar.age file and verify it by downloading it again.

    Only adapter-classified transient PUT failures are retried. The object
    key must be create-only at the provider. This function never decrypts,
    modifies, or deletes the source or any remote object.
    """
    path = Path(source)
    _validate_object_key(object_key)
    if timeout_seconds <= 0 or retry_delay_seconds < 0:
        raise ValueError("Los tiempos deben ser positivos (o cero para la espera).")
    if not 1 <= max_attempts <= 5:
        raise ValueError("max_attempts debe estar entre 1 y 5.")
    if path.is_symlink() or not path.is_file() or path.suffixes[-2:] != [".tar", ".age"]:
        raise ValueError("La entrada debe ser un archivo regular .tar.age, no un enlace simbólico.")
    size_bytes = path.stat().st_size
    if size_bytes <= 0:
        raise ValueError("El respaldo cifrado está vacío.")

    expected_hash = _sha256(path)
    def verify_remote_object() -> None:
        # Provider ETags are not assumed to be SHA-256.
        with tempfile.TemporaryDirectory(prefix="trading-backup-verify-") as temp_dir:
            downloaded = Path(temp_dir) / "remote.tar.age"
            adapter.download_file(object_key, downloaded, timeout_seconds=timeout_seconds)
            if not downloaded.is_file() or downloaded.stat().st_size != size_bytes:
                raise BackupIntegrityError("El tamaño del objeto remoto no coincide.")
            if _sha256(downloaded) != expected_hash:
                raise BackupIntegrityError("El SHA-256 del objeto remoto no coincide.")

    attempts = 0
    verified_existing_object = False
    while True:
        attempts += 1
        try:
            adapter.put_file(path, object_key, timeout_seconds=timeout_seconds)
            break
        except BackupObjectAlreadyExistsError:
            # A timed-out earlier attempt may already have completed remotely.
            # Accept only an exact match; never overwrite an existing object.
            verify_remote_object()
            verified_existing_object = True
            break
        except BackupStorageTransientError:
            if attempts >= max_attempts:
                raise
            sleeper(retry_delay_seconds * (2 ** (attempts - 1)))

    if not verified_existing_object:
        verify_remote_object()

    # Detect accidental mutation of the local file during transfer.
    if path.stat().st_size != size_bytes or _sha256(path) != expected_hash:
        raise BackupIntegrityError("El archivo local cambió durante la transferencia.")

    return BackupUploadResult(
        object_key=object_key,
        size_bytes=size_bytes,
        sha256=expected_hash,
        upload_attempts=attempts,
    )
