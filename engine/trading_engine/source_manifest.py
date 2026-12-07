"""Signed provenance manifests for normalized historical market datasets.

A valid signature authenticates the configured ingestion signer, not the exchange
or the economic truth of the market data.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import base64
import hashlib
import json
import re
from typing import Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from .ohlcv import ValidatedDataset


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_DOMAIN = b"TRADING-INTELIGENTE-SOURCE-MANIFEST-V1\x00"


class SourceManifestError(ValueError):
    """The signed source manifest is invalid or does not match its dataset."""


def _utc(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise SourceManifestError(f"{field} debe ser datetime con zona UTC.")
    if value.utcoffset() != timedelta(0):
        raise SourceManifestError(f"{field} debe estar expresado en UTC.")


def _iso(value: datetime) -> str:
    _utc(value, "timestamp")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


@dataclass(frozen=True, slots=True)
class SourceDatasetManifest:
    manifest_version: int
    manifest_id: str
    ingestion_id: str
    source: str
    market: str
    endpoint: str
    symbol: str
    interval: str
    requested_start: datetime
    requested_end: datetime
    captured_at: datetime
    issued_at: datetime
    bar_count: int
    first_open_time: datetime
    last_open_time: datetime
    gaps: tuple[datetime, ...]
    normalized_sha256: str
    raw_payload_sha256: str | None
    normalizer_version: str
    key_id: str
    signature_b64: str

    def __post_init__(self) -> None:
        if self.manifest_version != 1 or isinstance(self.manifest_version, bool):
            raise SourceManifestError("Versión de manifiesto no soportada.")
        for field in ("manifest_id", "ingestion_id", "key_id"):
            value = getattr(self, field)
            if not isinstance(value, str) or not _ID_RE.fullmatch(value):
                raise SourceManifestError(f"{field} no tiene un formato válido.")
        for field in ("source", "market", "endpoint", "symbol", "interval", "normalizer_version"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise SourceManifestError(f"{field} es obligatorio.")
        for field in (
            "requested_start", "requested_end", "captured_at", "issued_at",
            "first_open_time", "last_open_time",
        ):
            _utc(getattr(self, field), field)
        if self.requested_end <= self.requested_start:
            raise SourceManifestError("El rango solicitado no es válido.")
        if self.issued_at < self.captured_at:
            raise SourceManifestError("issued_at no puede ser anterior a captured_at.")
        if isinstance(self.bar_count, bool) or not isinstance(self.bar_count, int) or self.bar_count < 1:
            raise SourceManifestError("bar_count debe ser un entero positivo.")
        if self.last_open_time < self.first_open_time:
            raise SourceManifestError("El rango temporal de barras no es válido.")
        if not isinstance(self.gaps, tuple):
            raise SourceManifestError("gaps debe ser una tupla.")
        for gap in self.gaps:
            _utc(gap, "gap")
        if not isinstance(self.normalized_sha256, str) or not _SHA256_RE.fullmatch(self.normalized_sha256):
            raise SourceManifestError("normalized_sha256 debe ser SHA-256 hexadecimal.")
        if self.raw_payload_sha256 is not None and (
            not isinstance(self.raw_payload_sha256, str)
            or not _SHA256_RE.fullmatch(self.raw_payload_sha256)
        ):
            raise SourceManifestError("raw_payload_sha256 debe ser SHA-256 hexadecimal.")
        if not isinstance(self.signature_b64, str) or not self.signature_b64:
            raise SourceManifestError("signature_b64 es obligatorio.")


def _payload(manifest: SourceDatasetManifest) -> dict[str, object]:
    """Return the complete versioned payload, excluding only the signature."""
    return {
        "manifest_version": manifest.manifest_version,
        "manifest_id": manifest.manifest_id,
        "ingestion_id": manifest.ingestion_id,
        "source": manifest.source,
        "market": manifest.market,
        "endpoint": manifest.endpoint,
        "symbol": manifest.symbol,
        "interval": manifest.interval,
        "requested_start": _iso(manifest.requested_start),
        "requested_end": _iso(manifest.requested_end),
        "captured_at": _iso(manifest.captured_at),
        "issued_at": _iso(manifest.issued_at),
        "bar_count": manifest.bar_count,
        "first_open_time": _iso(manifest.first_open_time),
        "last_open_time": _iso(manifest.last_open_time),
        "gaps": [_iso(value) for value in manifest.gaps],
        "normalized_sha256": manifest.normalized_sha256,
        "raw_payload_sha256": manifest.raw_payload_sha256,
        "normalizer_version": manifest.normalizer_version,
        "key_id": manifest.key_id,
    }


def canonical_manifest_bytes(manifest: SourceDatasetManifest) -> bytes:
    """Encode the constrained JSON payload deterministically with domain separation."""
    try:
        encoded = json.dumps(
            _payload(manifest),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise SourceManifestError("No se pudo canonicalizar el manifiesto.") from exc
    return _DOMAIN + encoded


def _constructor_fields(manifest: SourceDatasetManifest) -> dict[str, object]:
    return {
        "manifest_version": manifest.manifest_version,
        "manifest_id": manifest.manifest_id,
        "ingestion_id": manifest.ingestion_id,
        "source": manifest.source,
        "market": manifest.market,
        "endpoint": manifest.endpoint,
        "symbol": manifest.symbol,
        "interval": manifest.interval,
        "requested_start": manifest.requested_start,
        "requested_end": manifest.requested_end,
        "captured_at": manifest.captured_at,
        "issued_at": manifest.issued_at,
        "bar_count": manifest.bar_count,
        "first_open_time": manifest.first_open_time,
        "last_open_time": manifest.last_open_time,
        "gaps": manifest.gaps,
        "normalized_sha256": manifest.normalized_sha256,
        "raw_payload_sha256": manifest.raw_payload_sha256,
        "normalizer_version": manifest.normalizer_version,
        "key_id": manifest.key_id,
    }


def sign_source_dataset_manifest(
    dataset: ValidatedDataset,
    *,
    manifest_id: str,
    ingestion_id: str,
    market: str,
    endpoint: str,
    issued_at: datetime,
    key_id: str,
    private_key: Ed25519PrivateKey,
    raw_payload: bytes | None = None,
    raw_payload_sha256: str | None = None,
    normalizer_version: str = "1",
) -> SourceDatasetManifest:
    """Create a signed manifest; the caller must protect the private key."""
    if not isinstance(dataset, ValidatedDataset) or not dataset.bars:
        raise SourceManifestError("Se requiere un ValidatedDataset no vacío.")
    if not isinstance(private_key, Ed25519PrivateKey):
        raise SourceManifestError("private_key debe ser Ed25519PrivateKey.")
    if raw_payload is not None and not isinstance(raw_payload, bytes):
        raise SourceManifestError("raw_payload debe ser bytes.")
    if raw_payload is not None and raw_payload_sha256 is not None:
        raise SourceManifestError("Indica raw_payload o raw_payload_sha256, no ambos.")
    if raw_payload is not None:
        raw_payload_sha256 = hashlib.sha256(raw_payload).hexdigest()
    if raw_payload_sha256 is not None and (
        not isinstance(raw_payload_sha256, str)
        or not _SHA256_RE.fullmatch(raw_payload_sha256)
    ):
        raise SourceManifestError("raw_payload_sha256 debe ser SHA-256 hexadecimal.")
    source = dataset.manifest
    unsigned = SourceDatasetManifest(
        manifest_version=1,
        manifest_id=manifest_id,
        ingestion_id=ingestion_id,
        source=source.source,
        market=market,
        endpoint=endpoint,
        symbol=source.symbol,
        interval=source.interval,
        requested_start=source.requested_start,
        requested_end=source.requested_end,
        captured_at=source.captured_at,
        issued_at=issued_at,
        bar_count=source.bar_count,
        first_open_time=dataset.bars[0].open_time,
        last_open_time=dataset.bars[-1].open_time,
        gaps=source.gaps,
        normalized_sha256=source.content_sha256,
        raw_payload_sha256=raw_payload_sha256,
        normalizer_version=normalizer_version,
        key_id=key_id,
        signature_b64="pending",
    )
    signature = private_key.sign(canonical_manifest_bytes(unsigned))
    return SourceDatasetManifest(
        **{
            **_constructor_fields(unsigned),
            "signature_b64": base64.b64encode(signature).decode("ascii"),
        }
    )


def verify_source_dataset_manifest(
    manifest: SourceDatasetManifest,
    *,
    dataset: ValidatedDataset,
    trusted_public_keys: Mapping[str, Ed25519PublicKey],
    raw_payload: bytes | None = None,
    raw_payload_sha256: str | None = None,
) -> None:
    """Verify signer trust, signature and exact correspondence to the dataset."""
    if not isinstance(manifest, SourceDatasetManifest):
        raise SourceManifestError("Tipo de manifiesto no válido.")
    if not isinstance(dataset, ValidatedDataset) or not dataset.bars:
        raise SourceManifestError("Se requiere un ValidatedDataset no vacío.")
    public_key = trusted_public_keys.get(manifest.key_id)
    if not isinstance(public_key, Ed25519PublicKey):
        raise SourceManifestError("key_id desconocido o no confiable.")
    try:
        signature = base64.b64decode(manifest.signature_b64, validate=True)
        public_key.verify(signature, canonical_manifest_bytes(manifest))
    except (ValueError, InvalidSignature) as exc:
        raise SourceManifestError("La firma del manifiesto no es válida.") from exc

    if raw_payload is not None and not isinstance(raw_payload, bytes):
        raise SourceManifestError("raw_payload debe ser bytes.")
    if raw_payload is not None and raw_payload_sha256 is not None:
        raise SourceManifestError("Indica raw_payload o raw_payload_sha256, no ambos.")
    supplied_raw_digest = (
        hashlib.sha256(raw_payload).hexdigest()
        if raw_payload is not None
        else raw_payload_sha256
    )
    if raw_payload_sha256 is not None and (
        not isinstance(raw_payload_sha256, str)
        or not _SHA256_RE.fullmatch(raw_payload_sha256)
    ):
        raise SourceManifestError("raw_payload_sha256 debe ser SHA-256 hexadecimal.")
    if manifest.raw_payload_sha256 is not None:
        if supplied_raw_digest != manifest.raw_payload_sha256:
            raise SourceManifestError("El payload bruto no coincide con su huella firmada.")
    elif supplied_raw_digest is not None:
        raise SourceManifestError("El manifiesto no declara una huella de payload bruto.")

    source = dataset.manifest
    expected = (
        manifest.source == source.source,
        manifest.symbol == source.symbol,
        manifest.interval == source.interval,
        manifest.requested_start == source.requested_start,
        manifest.requested_end == source.requested_end,
        manifest.captured_at == source.captured_at,
        manifest.bar_count == source.bar_count == len(dataset.bars),
        manifest.first_open_time == dataset.bars[0].open_time,
        manifest.last_open_time == dataset.bars[-1].open_time,
        manifest.gaps == source.gaps,
        manifest.normalized_sha256 == source.content_sha256,
    )
    if not all(expected):
        raise SourceManifestError("El manifiesto firmado no corresponde al dataset recibido.")
