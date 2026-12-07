"""Atomic persistence for verified, signed historical OHLCV ingestions.

The original Binance response pages are stored as a bounded binary bundle in the
same relational transaction as the signed manifest and normalized bars. No
filesystem path or public HTTP endpoint is involved.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import uuid
from typing import Mapping

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trading_engine.ohlcv import validate_ohlcv_dataset

from trading_engine.source_manifest import (
    SourceDatasetManifest,
    verify_source_dataset_manifest,
)

from app.db.models import HistoricalDatasetModel, HistoricalOHLCVBarModel
from app.services.binance_historical_ingestion import SignedHistoricalIngestion


_MAX_EVIDENCE_BYTES = 32 * 1024 * 1024


class HistoricalDatasetPersistenceError(RuntimeError):
    """A signed historical dataset could not be persisted safely."""


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _validate_decimal_storage(value: Decimal, field: str) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise HistoricalDatasetPersistenceError(f"{field} debe ser Decimal finito.")
    if len(str(value)) > 64:
        raise HistoricalDatasetPersistenceError(f"{field} supera el máximo de 64 caracteres persistibles.")


def _manifest_json(manifest: SourceDatasetManifest) -> dict:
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
        "signature_b64": manifest.signature_b64,
    }


class HistoricalDatasetPersistenceService:
    """Persist only signature-verified datasets; duplicate retries are idempotent."""

    def persist(
        self,
        session: Session,
        ingestion: SignedHistoricalIngestion,
        *,
        trusted_public_keys: Mapping[str, Ed25519PublicKey],
    ) -> str:
        if not isinstance(session, Session):
            raise HistoricalDatasetPersistenceError("Se requiere una sesión SQLAlchemy.")
        if not isinstance(ingestion, SignedHistoricalIngestion):
            raise HistoricalDatasetPersistenceError("Se requiere una ingestión firmada válida.")

        download = ingestion.download
        manifest = ingestion.manifest
        raw_evidence = download.raw_evidence
        if not isinstance(raw_evidence, bytes) or not raw_evidence:
            raise HistoricalDatasetPersistenceError("La evidencia original está vacía o no es binaria.")
        if len(raw_evidence) > _MAX_EVIDENCE_BYTES:
            raise HistoricalDatasetPersistenceError("La evidencia original supera el máximo de 32 MiB.")
        if sha256(raw_evidence).hexdigest() != download.raw_payload_sha256:
            raise HistoricalDatasetPersistenceError("La evidencia original no coincide con su SHA-256.")
        if manifest.raw_payload_sha256 != download.raw_payload_sha256:
            raise HistoricalDatasetPersistenceError("La huella de evidencia no coincide con el manifiesto firmado.")
        if isinstance(download.page_count, bool) or not isinstance(download.page_count, int) or download.page_count < 1:
            raise HistoricalDatasetPersistenceError("page_count debe ser un entero positivo.")

        try:
            revalidated_dataset = validate_ohlcv_dataset(
                download.dataset.bars,
                requested_start=download.dataset.manifest.requested_start,
                requested_end=download.dataset.manifest.requested_end,
                captured_at=download.dataset.manifest.captured_at,
                allow_gaps=bool(download.dataset.manifest.gaps),
            )
        except (TypeError, ValueError) as exc:
            raise HistoricalDatasetPersistenceError("El dataset OHLCV no supera la validación estructural.") from exc
        if revalidated_dataset.manifest != download.dataset.manifest:
            raise HistoricalDatasetPersistenceError("La huella declarada del dataset no coincide con sus velas.")

        try:
            verify_source_dataset_manifest(
                manifest,
                dataset=download.dataset,
                trusted_public_keys=trusted_public_keys,
                raw_payload=raw_evidence,
            )
        except (TypeError, ValueError) as exc:
            raise HistoricalDatasetPersistenceError("La firma, el dataset o la evidencia no superaron la verificación.") from exc

        for bar in download.dataset.bars:
            for field in ("open", "high", "low", "close", "volume"):
                _validate_decimal_storage(getattr(bar, field), field)

        manifest_json = _manifest_json(manifest)
        try:
            with session.begin():
                existing = session.scalar(
                    select(HistoricalDatasetModel).where(
                        HistoricalDatasetModel.ingestion_id == manifest.ingestion_id
                    )
                )
                if existing is not None:
                    same = (
                        existing.manifest_id == manifest.manifest_id
                        and existing.normalized_sha256 == manifest.normalized_sha256
                        and existing.raw_payload_sha256 == manifest.raw_payload_sha256
                        and existing.raw_evidence == raw_evidence
                        and existing.signature_b64 == manifest.signature_b64
                        and existing.manifest_json == manifest_json
                    )
                    if not same:
                        raise HistoricalDatasetPersistenceError(
                            "ingestion_id ya existe con contenido o procedencia diferente."
                        )
                    return existing.ingestion_id

                record = HistoricalDatasetModel(
                    ingestion_id=manifest.ingestion_id,
                    manifest_id=manifest.manifest_id,
                    source=manifest.source,
                    market=manifest.market,
                    endpoint=manifest.endpoint,
                    symbol=manifest.symbol,
                    interval=manifest.interval,
                    requested_start=manifest.requested_start,
                    requested_end=manifest.requested_end,
                    captured_at=manifest.captured_at,
                    issued_at=manifest.issued_at,
                    first_open_time=manifest.first_open_time,
                    last_open_time=manifest.last_open_time,
                    bar_count=manifest.bar_count,
                    page_count=download.page_count,
                    normalized_sha256=manifest.normalized_sha256,
                    raw_payload_sha256=manifest.raw_payload_sha256,
                    normalizer_version=manifest.normalizer_version,
                    key_id=manifest.key_id,
                    gaps_json=[_iso(value) for value in manifest.gaps],
                    signature_b64=manifest.signature_b64,
                    manifest_json=manifest_json,
                    raw_evidence=raw_evidence,
                    raw_evidence_size=len(raw_evidence),
                    created_at=datetime.now(timezone.utc),
                )
                session.add(record)
                session.flush()
                for bar in download.dataset.bars:
                    session.add(
                        HistoricalOHLCVBarModel(
                            id=str(uuid.uuid4()),
                            ingestion_id=manifest.ingestion_id,
                            symbol=bar.symbol,
                            interval=bar.interval,
                            open_time=bar.open_time,
                            close_time=bar.close_time,
                            open=str(bar.open),
                            high=str(bar.high),
                            low=str(bar.low),
                            close=str(bar.close),
                            volume=str(bar.volume),
                            source=bar.source,
                            ingested_at=bar.ingested_at,
                        )
                    )
            return manifest.ingestion_id
        except HistoricalDatasetPersistenceError:
            raise
        except IntegrityError as exc:
            session.rollback()
            raise HistoricalDatasetPersistenceError(
                "La ingestión o uno de sus identificadores ya existe; no se sobrescribió ningún dato."
            ) from exc
        except Exception:
            session.rollback()
            raise
