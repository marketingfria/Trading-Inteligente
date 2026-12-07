import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import HistoricalDatasetModel, HistoricalOHLCVBarModel
from app.services.binance_historical_ingestion import BinanceHistoricalIngestionService
from app.services.binance_historical_klines import BinanceHistoricalKlineClient
from app.services.historical_dataset_recovery import (
    HistoricalDatasetRecoveryError,
    HistoricalDatasetRecoveryService,
)
from app.services.historical_dataset_persistence import (
    HistoricalDatasetPersistenceError,
    HistoricalDatasetPersistenceService,
)


UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _ms(value):
    delta = value - EPOCH
    return delta.days * 86_400_000 + delta.seconds * 1000


def _candle(open_at):
    timestamp = _ms(open_at)
    return [
        timestamp, "100.0", "102.0", "99.0", "101.0", "12.5",
        timestamp + 59_999, "1262.5", 10, "5.0", "505.0", "0",
    ]


def _signed_ingestion():
    captured = START + timedelta(minutes=2)
    raw_pages = json.dumps([
        _candle(START),
        _candle(START + timedelta(minutes=1)),
    ]).encode()
    client = BinanceHistoricalKlineClient(transport=lambda params, timeout: raw_pages)
    private_key = Ed25519PrivateKey.generate()
    service = BinanceHistoricalIngestionService(
        client,
        key_id="persistence-test-key",
        signing_key=private_key,
    )
    ingestion = service.ingest(
        symbol="BTCUSDT",
        interval="1m",
        requested_start=START,
        requested_end=captured,
        captured_at=captured,
        issued_at=captured + timedelta(seconds=1),
        manifest_id="manifest-persist-test-01",
        ingestion_id="ingestion-persist-test-01",
    )
    return ingestion, private_key


def _session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine, Session(engine)


def test_persists_signed_manifest_raw_evidence_and_bars_atomically():
    ingestion, private_key = _signed_ingestion()
    engine, session = _session()
    try:
        service = HistoricalDatasetPersistenceService()
        result = service.persist(
            session,
            ingestion,
            trusted_public_keys={"persistence-test-key": private_key.public_key()},
        )
        assert result == "ingestion-persist-test-01"
        dataset = session.get(HistoricalDatasetModel, result)
        assert dataset is not None
        assert dataset.manifest_id == ingestion.manifest.manifest_id
        assert dataset.raw_evidence == ingestion.download.raw_evidence
        assert dataset.raw_evidence_size == len(ingestion.download.raw_evidence)
        assert dataset.raw_payload_sha256 == ingestion.manifest.raw_payload_sha256
        assert dataset.manifest_json["signature_b64"] == ingestion.manifest.signature_b64
        assert session.scalar(
            select(func.count()).select_from(HistoricalOHLCVBarModel)
        ) == 2
    finally:
        session.close()
        engine.dispose()


def test_same_signed_ingestion_retry_is_idempotent_and_does_not_duplicate_bars():
    ingestion, private_key = _signed_ingestion()
    engine, session = _session()
    try:
        service = HistoricalDatasetPersistenceService()
        trusted = {"persistence-test-key": private_key.public_key()}
        first = service.persist(session, ingestion, trusted_public_keys=trusted)
        second = service.persist(session, ingestion, trusted_public_keys=trusted)
        assert first == second
        assert session.scalar(
            select(func.count()).select_from(HistoricalDatasetModel)
        ) == 1
        assert session.scalar(
            select(func.count()).select_from(HistoricalOHLCVBarModel)
        ) == 2
    finally:
        session.close()
        engine.dispose()


def test_rejects_tampered_raw_evidence_before_database_write():
    ingestion, private_key = _signed_ingestion()
    tampered_download = replace(ingestion.download, raw_evidence=b"tampered")
    tampered_ingestion = replace(ingestion, download=tampered_download)
    engine, session = _session()
    try:
        with pytest.raises(HistoricalDatasetPersistenceError, match="SHA-256"):
            HistoricalDatasetPersistenceService().persist(
                session,
                tampered_ingestion,
                trusted_public_keys={"persistence-test-key": private_key.public_key()},
            )
        assert session.scalar(
            select(func.count()).select_from(HistoricalDatasetModel)
        ) == 0
        assert session.scalar(
            select(func.count()).select_from(HistoricalOHLCVBarModel)
        ) == 0
    finally:
        session.close()
        engine.dispose()


def test_rejects_untrusted_signing_key_before_database_write():
    ingestion, _ = _signed_ingestion()
    engine, session = _session()
    try:
        with pytest.raises(HistoricalDatasetPersistenceError, match="verificación"):
            HistoricalDatasetPersistenceService().persist(
                session,
                ingestion,
                trusted_public_keys={},
            )
        assert session.scalar(
            select(func.count()).select_from(HistoricalDatasetModel)
        ) == 0
    finally:
        session.close()
        engine.dispose()



def test_recovery_reconstructs_exact_decimal_lexemes_and_reverifies_signature():
    ingestion, private_key = _signed_ingestion()
    engine, session = _session()
    try:
        trusted = {"persistence-test-key": private_key.public_key()}
        persistence = HistoricalDatasetPersistenceService()
        persistence.persist(session, ingestion, trusted_public_keys=trusted)

        recovered = HistoricalDatasetRecoveryService().load_verified(
            session,
            ingestion.manifest.ingestion_id,
            trusted_public_keys=trusted,
        )

        assert recovered.manifest == ingestion.manifest
        assert recovered.download.dataset.manifest.content_sha256 == ingestion.download.dataset.manifest.content_sha256
        assert [str(bar.open) for bar in recovered.download.dataset.bars] == [
            str(bar.open) for bar in ingestion.download.dataset.bars
        ]
        stored = session.scalar(
            select(HistoricalOHLCVBarModel).where(
                HistoricalOHLCVBarModel.ingestion_id == ingestion.manifest.ingestion_id
            )
        )
        assert stored.open == "100.0"
        assert stored.open == str(ingestion.download.dataset.bars[0].open)
    finally:
        session.close()
        engine.dispose()


def test_recovery_rejects_tampered_normalized_bar():
    ingestion, private_key = _signed_ingestion()
    engine, session = _session()
    try:
        trusted = {"persistence-test-key": private_key.public_key()}
        HistoricalDatasetPersistenceService().persist(
            session,
            ingestion,
            trusted_public_keys=trusted,
        )
        stored = session.scalar(
            select(HistoricalOHLCVBarModel).where(
                HistoricalOHLCVBarModel.ingestion_id == ingestion.manifest.ingestion_id
            )
        )
        stored.open = "999.0"
        session.commit()

        with pytest.raises(HistoricalDatasetRecoveryError):
            HistoricalDatasetRecoveryService().load_verified(
                session,
                ingestion.manifest.ingestion_id,
                trusted_public_keys=trusted,
            )
    finally:
        session.close()
        engine.dispose()



def test_recovery_rejects_corrupted_raw_page_bundle():
    ingestion, private_key = _signed_ingestion()
    engine, session = _session()
    try:
        trusted = {"persistence-test-key": private_key.public_key()}
        HistoricalDatasetPersistenceService().persist(
            session,
            ingestion,
            trusted_public_keys=trusted,
        )
        stored = session.get(HistoricalDatasetModel, ingestion.manifest.ingestion_id)
        stored.raw_evidence = (2).to_bytes(8, "big") + b"{}"
        stored.raw_evidence_size = len(stored.raw_evidence)
        session.commit()

        with pytest.raises(HistoricalDatasetRecoveryError, match="lista de klines"):
            HistoricalDatasetRecoveryService().load_verified(
                session,
                ingestion.manifest.ingestion_id,
                trusted_public_keys=trusted,
            )
    finally:
        session.close()
        engine.dispose()
