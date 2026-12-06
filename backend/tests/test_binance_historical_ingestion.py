import json
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.services.binance_historical_ingestion import BinanceHistoricalIngestionService
from app.services.binance_historical_klines import BinanceHistoricalKlineClient
from trading_engine.source_manifest import verify_source_dataset_manifest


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


def test_internal_ingestion_signs_normalized_dataset_and_raw_page_digest():
    captured = START + timedelta(minutes=2)
    raw_pages = json.dumps([
        _candle(START),
        _candle(START + timedelta(minutes=1)),
    ]).encode()
    client = BinanceHistoricalKlineClient(
        transport=lambda params, timeout: raw_pages
    )
    private_key = Ed25519PrivateKey.generate()
    service = BinanceHistoricalIngestionService(
        client,
        key_id="test-ingestion-key",
        signing_key=private_key,
    )

    result = service.ingest(
        symbol="BTCUSDT",
        interval="1m",
        requested_start=START,
        requested_end=captured,
        captured_at=captured,
        issued_at=captured + timedelta(seconds=1),
        manifest_id="manifest-binance-test-01",
        ingestion_id="ingestion-binance-test-01",
    )

    verify_source_dataset_manifest(
        result.manifest,
        dataset=result.download.dataset,
        trusted_public_keys={"test-ingestion-key": private_key.public_key()},
        raw_payload_sha256=result.download.raw_payload_sha256,
    )
    assert result.manifest.market == "SPOT"
    assert result.manifest.endpoint == "/api/v3/klines"
    assert result.manifest.raw_payload_sha256 == result.download.raw_payload_sha256
    assert result.manifest.normalized_sha256 == result.download.dataset.manifest.content_sha256
    assert result.manifest.bar_count == 2
