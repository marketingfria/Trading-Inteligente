"""Durable trust registry for Ed25519 source-manifest signing keys.

Only public keys are stored. Private signing keys must remain in a separate
secret-management system and must never be written to this database.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import base64
import re
import sqlite3
from pathlib import Path
import os
import stat

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


_KEY_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class TrustedKeyStoreError(ValueError):
    """A trusted signing key cannot be safely registered or used."""


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise TrustedKeyStoreError(f"{field} debe incluir zona horaria UTC.")
    if value.utcoffset() != timedelta(0):
        raise TrustedKeyStoreError(f"{field} debe estar expresado en UTC.")
    return value.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return _utc(value, "timestamp").isoformat(timespec="microseconds")


class SQLiteTrustedKeyStore:
    """SQLite-backed allowlist with immutable key IDs and explicit revocation.

    Share the same durable database among processes that must observe the same
    trust decisions. This store is not a distributed multi-host key service.
    """

    def __init__(self, database_path: str | Path) -> None:
        if str(database_path) == ":memory:":
            raise TrustedKeyStoreError("El almacén de claves debe ser persistente.")
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with closing(self._connect()) as connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS trusted_ed25519_keys (
                        key_id TEXT PRIMARY KEY,
                        public_key_b64 TEXT NOT NULL,
                        status TEXT NOT NULL CHECK (status IN ('active', 'revoked')),
                        created_at TEXT NOT NULL,
                        revoked_at TEXT,
                        revocation_reason TEXT,
                        CHECK (
                            (status = 'active' AND revoked_at IS NULL AND revocation_reason IS NULL)
                            OR
                            (status = 'revoked' AND revoked_at IS NOT NULL
                             AND revocation_reason IS NOT NULL)
                        )
                    )
                    """
                )
            if os.name == "posix":
                try:
                    os.chmod(self.database_path, stat.S_IRUSR | stat.S_IWUSR)
                except OSError as exc:
                    raise TrustedKeyStoreError(
                        "No se pudieron restringir los permisos del almacén de claves."
                    ) from exc
        except sqlite3.Error as exc:
            raise TrustedKeyStoreError("No se pudo inicializar el almacén de claves.") from exc

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    @staticmethod
    def _validate_key_id(key_id: str) -> None:
        if not isinstance(key_id, str) or not _KEY_ID_RE.fullmatch(key_id):
            raise TrustedKeyStoreError("key_id no tiene un formato válido.")

    def add_key(
        self,
        key_id: str,
        public_key: Ed25519PublicKey,
        *,
        created_at: datetime | None = None,
    ) -> None:
        """Register a new public key. Existing IDs can never be overwritten."""
        self._validate_key_id(key_id)
        if not isinstance(public_key, Ed25519PublicKey):
            raise TrustedKeyStoreError("public_key debe ser Ed25519PublicKey.")
        created = _iso(created_at or datetime.now(timezone.utc))
        raw = public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        encoded = base64.b64encode(raw).decode("ascii")
        try:
            with closing(self._connect()) as connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    """
                    INSERT INTO trusted_ed25519_keys
                        (key_id, public_key_b64, status, created_at)
                    VALUES (?, ?, 'active', ?)
                    """,
                    (key_id, encoded, created),
                )
                connection.commit()
        except sqlite3.IntegrityError as exc:
            raise TrustedKeyStoreError(
                "key_id ya existe; los identificadores de clave son inmutables."
            ) from exc
        except sqlite3.Error as exc:
            raise TrustedKeyStoreError("No se pudo registrar la clave pública.") from exc

    def revoke_key(
        self,
        key_id: str,
        *,
        reason: str,
        revoked_at: datetime | None = None,
    ) -> None:
        """Revoke an active key; revoked IDs cannot be reactivated or reused."""
        self._validate_key_id(key_id)
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
            raise TrustedKeyStoreError("La razón de revocación es obligatoria (máximo 500 caracteres).")
        revoked = _utc(revoked_at or datetime.now(timezone.utc), "revoked_at")
        try:
            with closing(self._connect()) as connection:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT created_at, status FROM trusted_ed25519_keys WHERE key_id = ?",
                    (key_id,),
                ).fetchone()
                if row is None:
                    raise TrustedKeyStoreError("No se puede revocar una clave desconocida.")
                if row[1] != "active":
                    raise TrustedKeyStoreError("La clave ya está revocada.")
                created = datetime.fromisoformat(row[0])
                if revoked < created:
                    raise TrustedKeyStoreError("revoked_at no puede ser anterior a created_at.")
                connection.execute(
                    """
                    UPDATE trusted_ed25519_keys
                    SET status = 'revoked', revoked_at = ?, revocation_reason = ?
                    WHERE key_id = ? AND status = 'active'
                    """,
                    (_iso(revoked), reason.strip(), key_id),
                )
                connection.commit()
        except TrustedKeyStoreError:
            raise
        except sqlite3.Error as exc:
            raise TrustedKeyStoreError("No se pudo revocar la clave pública.") from exc

    def load_active_public_keys(
        self,
        *,
        as_of: datetime | None = None,
    ) -> dict[str, Ed25519PublicKey]:
        """Return only keys active at the requested UTC instant."""
        instant = _utc(as_of or datetime.now(timezone.utc), "as_of")
        try:
            with closing(self._connect()) as connection:
                rows = connection.execute(
                    """
                    SELECT key_id, public_key_b64
                    FROM trusted_ed25519_keys
                    WHERE status = 'active' AND created_at <= ?
                    ORDER BY key_id
                    """,
                    (_iso(instant),),
                ).fetchall()
        except sqlite3.Error as exc:
            raise TrustedKeyStoreError("No se pudieron cargar las claves confiables.") from exc

        keys: dict[str, Ed25519PublicKey] = {}
        try:
            for key_id, encoded in rows:
                raw = base64.b64decode(encoded, validate=True)
                keys[key_id] = Ed25519PublicKey.from_public_bytes(raw)
        except (ValueError, TypeError) as exc:
            raise TrustedKeyStoreError("El almacén contiene una clave pública corrupta.") from exc
        return keys
