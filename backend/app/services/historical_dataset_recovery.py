"""Load and re-verify persisted historical data before authenticated research use."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from decimal import Decimal
from hashlib import sha256
from typing import Mapping

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from sqlalchemy import select
from sqlalchemy.orm import Session

from trading_engine.ohlcv import OHLCVBar, validate_ohlcv_dataset
from trading_engine.source_manifest import (
    SourceDatasetManifest,
    SourceManifestError,
    verify_source_dataset_manifest,
)

from app.db.models import HistoricalDatasetModel, HistoricalOHLCVBarModel
from app.services.historical_dataset_persistence import _manifest_json
from app.services.binance_historical_ingestion import (
    SignedHistoricalIngestion,
)
from app.services.binance_historical_klines import (
    HistoricalKlineDownload,
)


class HistoricalDatasetRecoveryError(RuntimeError):
    """Persisted market data failed integrity, provenance, or schema checks."""


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime):
        raise HistoricalDatasetRecoveryError(f"{field} no es datetime.")
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_iso(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise HistoricalDatasetRecoveryError(f"{field} no es una fecha ISO válida.")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise HistoricalDatasetRecoveryError(f"{field} no es una fecha ISO válida.") from exc
    return _utc(parsed, field)


def _manifest_from_record(record: HistoricalDatasetModel) -> SourceDatasetManifest:
    data = record.manifest_json
    if not isinstance(data, dict):
        raise HistoricalDatasetRecoveryError("El manifiesto persistido no es un objeto JSON.")
    try:
        manifest = SourceDatasetManifest(
            manifest_version=data["manifest_version"],
            manifest_id=data["manifest_id"],
            ingestion_id=data["ingestion_id"],
            source=data["source"],
            market=data["market"],
            endpoint=data["endpoint"],
            symbol=data["symbol"],
            interval=data["interval"],
            requested_start=_parse_iso(data["requested_start"], "requested_start"),
            requested_end=_parse_iso(data["requested_end"], "requested_end"),
            captured_at=_parse_iso(data["captured_at"], "captured_at"),
            issued_at=_parse_iso(data["issued_at"], "issued_at"),
            bar_count=data["bar_count"],
            first_open_time=_parse_iso(data["first_open_time"], "first_open_time"),
            last_open_time=_parse_iso(data["last_open_time"], "last_open_time"),
            gaps=tuple(_parse_iso(value, "gap") for value in data["gaps"]),
            normalized_sha256=data["normalized_sha256"],
            raw_payload_sha256=data["raw_payload_sha256"],
            normalizer_version=data["normalizer_version"],
            key_id=data["key_id"],
            signature_b64=data["signature_b64"],
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise HistoricalDatasetRecoveryError("El manifiesto persistido está incompleto o malformado.") from exc

    expected_metadata = (
        record.manifest_id == manifest.manifest_id,
        record.ingestion_id == manifest.ingestion_id,
        record.source == manifest.source,
        record.market == manifest.market,
        record.endpoint == manifest.endpoint,
        record.symbol == manifest.symbol,
        record.interval == manifest.interval,
        _utc(record.requested_start, "requested_start") == manifest.requested_start,
        _utc(record.requested_end, "requested_end") == manifest.requested_end,
        _utc(record.captured_at, "captured_at") == manifest.captured_at,
        _utc(record.issued_at, "issued_at") == manifest.issued_at,
        record.bar_count == manifest.bar_count,
        _utc(record.first_open_time, "first_open_time") == manifest.first_open_time,
        _utc(record.last_open_time, "last_open_time") == manifest.last_open_time,
        record.normalized_sha256 == manifest.normalized_sha256,
        record.raw_payload_sha256 == manifest.raw_payload_sha256,
        record.normalizer_version == manifest.normalizer_version,
        record.key_id == manifest.key_id,
        record.signature_b64 == manifest.signature_b64,
        record.gaps_json == [value.isoformat(timespec="microseconds") for value in manifest.gaps],
    )
    if not all(expected_metadata):
        raise HistoricalDatasetRecoveryError("Los metadatos relacionales no coinciden con el manifiesto firmado.")
    if data != _manifest_json(manifest):
        raise HistoricalDatasetRecoveryError("El JSON del manifiesto contiene campos alterados o no reconocidos.")
    return manifest


def _validate_raw_bundle(raw_evidence: bytes, expected_pages: int) -> None:
    if len(raw_evidence) > 32 * 1024 * 1024:
        raise HistoricalDatasetRecoveryError("La evidencia bruta supera el máximo de 32 MiB.")
    offset = 0
    pages = 0
    while offset < len(raw_evidence):
        if len(raw_evidence) - offset < 8:
            raise HistoricalDatasetRecoveryError("El bundle de evidencia tiene un prefijo truncado.")
        page_size = int.from_bytes(raw_evidence[offset:offset + 8], "big", signed=False)
        offset += 8
        if page_size < 1 or page_size > 2 * 1024 * 1024 or offset + page_size > len(raw_evidence):
            raise HistoricalDatasetRecoveryError("El bundle de evidencia contiene una página truncada o fuera de límite.")
        page = raw_evidence[offset:offset + page_size]
        try:
            parsed = json.loads(page)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise HistoricalDatasetRecoveryError("Una página original del bundle no contiene JSON válido.") from exc
        if not isinstance(parsed, list):
            raise HistoricalDatasetRecoveryError("Una página original no es una lista de klines.")
        pages += 1
        offset += page_size
    if pages != expected_pages:
        raise HistoricalDatasetRecoveryError("page_count no coincide con el bundle de evidencia.")


class HistoricalDatasetRecoveryService:
    """Reconstruct the exact Decimal dataset and re-verify its signed evidence."""

    def load_verified(
        self,
        session: Session,
        ingestion_id: str,
        *,
        trusted_public_keys: Mapping[str, Ed25519PublicKey],
    ) -> SignedHistoricalIngestion:
        if not isinstance(session, Session):
            raise HistoricalDatasetRecoveryError("Se requiere una sesión SQLAlchemy.")
        if not isinstance(ingestion_id, str) or not ingestion_id.strip():
            raise HistoricalDatasetRecoveryError("ingestion_id es obligatorio.")

        record = session.get(HistoricalDatasetModel, ingestion_id)
        if record is None:
            raise HistoricalDatasetRecoveryError("No existe la ingestión solicitada.")
        manifest = _manifest_from_record(record)
        raw_evidence = record.raw_evidence
        if not isinstance(raw_evidence, bytes) or len(raw_evidence) != record.raw_evidence_size:
            raise HistoricalDatasetRecoveryError("La evidencia bruta está ausente o su tamaño no coincide.")
        _validate_raw_bundle(raw_evidence, record.page_count)
        raw_digest = sha256(raw_evidence).hexdigest()
        if raw_digest != record.raw_payload_sha256 or raw_digest != manifest.raw_payload_sha256:
            raise HistoricalDatasetRecoveryError("La evidencia bruta no coincide con la huella SHA-256 firmada.")
        if isinstance(record.page_count, bool) or not isinstance(record.page_count, int) or record.page_count < 1:
            raise HistoricalDatasetRecoveryError("page_count persistido no es válido.")

        rows = session.scalars(
            select(HistoricalOHLCVBarModel)
            .where(HistoricalOHLCVBarModel.ingestion_id == ingestion_id)
            .order_by(HistoricalOHLCVBarModel.open_time)
        ).all()
        if len(rows) != manifest.bar_count or len(rows) != record.bar_count:
            raise HistoricalDatasetRecoveryError("El número de velas persistidas no coincide con el manifiesto.")

        bars: list[OHLCVBar] = []
        try:
            for row in rows:
                decimal_values = {
                    field: Decimal(getattr(row, field))
                    for field in ("open", "high", "low", "close", "volume")
                }
                if row.symbol != manifest.symbol or row.interval != manifest.interval:
                    raise HistoricalDatasetRecoveryError("Una vela no coincide con el símbolo o intervalo firmado.")
                bars.append(
                    OHLCVBar(
                        symbol=row.symbol,
                        interval=row.interval,
                        open_time=_utc(row.open_time, "open_time"),
                        close_time=_utc(row.close_time, "close_time"),
                        open=decimal_values["open"],
                        high=decimal_values["high"],
                        low=decimal_values["low"],
                        close=decimal_values["close"],
                        volume=decimal_values["volume"],
                        source=row.source,
                        ingested_at=_utc(row.ingested_at, "ingested_at"),
                    )
                )
            dataset = validate_ohlcv_dataset(
                bars,
                requested_start=manifest.requested_start,
                requested_end=manifest.requested_end,
                captured_at=manifest.captured_at,
                allow_gaps=bool(manifest.gaps),
            )
            verify_source_dataset_manifest(
                manifest,
                dataset=dataset,
                trusted_public_keys=trusted_public_keys,
                raw_payload=raw_evidence,
            )
        except HistoricalDatasetRecoveryError:
            raise
        except (SourceManifestError, TypeError, ValueError) as exc:
            raise HistoricalDatasetRecoveryError(
                "El dataset reconstruido no superó la validación o la verificación criptográfica."
            ) from exc

        if (
            dataset.manifest.content_sha256 != record.normalized_sha256
            or dataset.manifest.bar_count != record.bar_count
            or tuple(dataset.manifest.gaps) != manifest.gaps
        ):
            raise HistoricalDatasetRecoveryError("La huella normalizada no coincide con el registro persistido.")

        download = HistoricalKlineDownload(
            dataset=dataset,
            raw_payload_sha256=raw_digest,
            raw_evidence=raw_evidence,
            page_count=record.page_count,
        )
        return SignedHistoricalIngestion(download=download, manifest=manifest)
