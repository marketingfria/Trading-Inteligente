"""Cloudflare R2 adapter using its S3-compatible API.

The caller supplies credentials at runtime. This module never reads environment
variables, persists credentials, logs request details, decrypts, or deletes.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any

from app.services.backup_storage import (
    BackupObjectAlreadyExistsError,
    BackupStorageError,
    BackupStorageTransientError,
)

_MAX_SINGLE_PUT_BYTES = 5 * 1024**3
_TRANSIENT_CODES = {
    "RequestTimeout", "RequestTimeoutException", "SlowDown", "InternalError",
    "ServiceUnavailable", "Throttling", "ThrottlingException",
}
_TRANSIENT_EXCEPTION_NAMES = {
    "ConnectTimeoutError", "ReadTimeoutError", "EndpointConnectionError",
    "ConnectionClosedError", "ConnectionError", "TimeoutError",
}


def create_r2_s3_client(
    *,
    endpoint_url: str,
    access_key_id: str,
    secret_access_key: str,
    timeout_seconds: float = 30.0,
) -> Any:
    """Create a boto3 R2 client with bounded socket timeouts and SDK retries off.

    Supply credentials from a secret manager/environment at runtime. The
    timeout bounds connection setup and socket inactivity, not total wall time.
    """
    try:
        parsed_endpoint = urlsplit(endpoint_url)
        hostname = parsed_endpoint.hostname or ""
        valid_endpoint = (
            parsed_endpoint.scheme == "https"
            and parsed_endpoint.username is None
            and parsed_endpoint.password is None
            and parsed_endpoint.port is None
            and parsed_endpoint.path in {"", "/"}
            and not parsed_endpoint.query
            and not parsed_endpoint.fragment
            and re.fullmatch(r"[0-9a-f]{32}\.r2\.cloudflarestorage\.com", hostname) is not None
        )
    except ValueError:
        valid_endpoint = False
    if not valid_endpoint:
        raise ValueError("El endpoint R2 debe usar el host oficial HTTPS de una cuenta Cloudflare.")
    if not access_key_id or not secret_access_key:
        raise ValueError("Faltan credenciales R2.")
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds debe ser positivo.")

    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        region_name="auto",
        config=Config(
            connect_timeout=timeout_seconds,
            read_timeout=timeout_seconds,
            retries={"total_max_attempts": 1},
        ),
    )


def _translate_provider_error(exc: Exception) -> None:
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        error = response.get("Error") or {}
        metadata = response.get("ResponseMetadata") or {}
        code = str(error.get("Code", ""))
        status = metadata.get("HTTPStatusCode")
        if code == "PreconditionFailed" or status == 412:
            raise BackupObjectAlreadyExistsError("El objeto de destino ya existe.") from exc
        if code in _TRANSIENT_CODES or status in {408, 409, 429, 500, 502, 503, 504}:
            raise BackupStorageTransientError("Fallo temporal del almacenamiento R2.") from exc
        raise BackupStorageError("El proveedor rechazó la operación de almacenamiento.") from exc

    if type(exc).__name__ in _TRANSIENT_EXCEPTION_NAMES:
        raise BackupStorageTransientError("Fallo temporal de conexión con R2.") from exc
    raise BackupStorageError("No se pudo completar la operación de almacenamiento R2.") from exc


class CloudflareR2BackupStorageAdapter:
    """Create-only R2 object adapter; no list, delete, or overwrite methods."""

    def __init__(self, client: Any, bucket: str, *, socket_timeout_seconds: float = 30.0):
        if not bucket or "/" in bucket or socket_timeout_seconds <= 0:
            raise ValueError("Bucket o timeout de R2 no válido.")
        self._client = client
        self._bucket = bucket
        self._socket_timeout_seconds = socket_timeout_seconds

    def _check_timeout(self, timeout_seconds: float) -> None:
        if timeout_seconds != self._socket_timeout_seconds:
            raise ValueError(
                "El timeout solicitado debe coincidir con el timeout configurado en el cliente boto3."
            )

    def put_file(self, source: Path, object_key: str, *, timeout_seconds: float) -> None:
        self._check_timeout(timeout_seconds)
        path = Path(source)
        if path.is_symlink() or not path.is_file():
            raise ValueError("La fuente debe ser un archivo regular, no un enlace simbólico.")
        size = path.stat().st_size
        if size <= 0 or size > _MAX_SINGLE_PUT_BYTES:
            raise ValueError("R2 PutObject admite aquí archivos de 1 byte a 5 GiB; no se usa multipart.")

        try:
            with path.open("rb") as stream:
                self._client.put_object(
                    Bucket=self._bucket,
                    Key=object_key,
                    Body=stream,
                    ContentLength=size,
                    ContentType="application/octet-stream",
                    IfNoneMatch="*",
                )
        except (BackupObjectAlreadyExistsError, BackupStorageTransientError, BackupStorageError):
            raise
        except Exception as exc:
            _translate_provider_error(exc)

    def download_file(self, object_key: str, destination: Path, *, timeout_seconds: float) -> None:
        self._check_timeout(timeout_seconds)
        target = Path(destination)
        created_target = False
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=object_key)
            body = response["Body"]
            try:
                with target.open("xb") as output:
                    created_target = True
                    shutil.copyfileobj(body, output, length=1024 * 1024)
            finally:
                body.close()
        except (BackupObjectAlreadyExistsError, BackupStorageTransientError, BackupStorageError):
            if created_target:
                target.unlink(missing_ok=True)
            raise
        except Exception as exc:
            if created_target:
                target.unlink(missing_ok=True)
            _translate_provider_error(exc)
