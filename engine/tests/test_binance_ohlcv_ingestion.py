import json
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from trading_engine.binance_ohlcv_ingestion import (
    BinanceOHLCVIngestionError,
    ingest_binance_spot_klines,
)
from trading_engine.source_manifest import verify_source_dataset_manifest


UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)
CAPTURED = START + timedelta(minutes=5)


def kline(offset_minutes=0, *, close_time_offset_ms=59_999):
    open_ms = int((START + timedelta(minutes=offset_minutes)).timestamp() * 1000)
    return [
        open_ms,
        "100.00",
        "105.00",
        "95.00",
        "102.00",
        "1.2500",
        open_ms + close_time_offset_ms,
        "127.5000",
        12,
        "0.5000",
        "51.0000",
        "0",
    ]


def raw(rows):
    return json.dumps(rows, separators=(",", ":")).encode("utf-8")


def ingest(payload, **overrides):
    args = {
        "symbol": "BTCUSDT",
        "interval": "1m",
        "requested_start": START,
        "requested_end": START + timedelta(minutes=4),
        "captured_at": CAPTURED,
        "manifest_id": "manifest-ingestion-test-1",
        "ingestion_id": "ingestion-test-1",
        "key_id": "binance-ingestion-test-key",
        "private_key": Ed25519PrivateKey.generate(),
    }
    args.update(overrides)
    return ingest_binance_spot_klines(payload, **args)


def test_normalizes_and_signs_exact_binance_spot_klines_payload():
    payload = raw([kline(0), kline(1)])
    result = ingest(payload)
    public_key = result.source_manifest
    assert result.dataset.manifest.bar_count == 2
    assert result.dataset.bars[0].symbol == "BTCUSDT"
    assert result.dataset.bars[0].source == "BINANCE_SPOT"
    assert result.source_manifest.market == "SPOT"
    assert result.source_manifest.endpoint == "/api/v3/klines"
    assert result.source_manifest.raw_payload_sha256 is not None

    private_key = None
    # The signer is deliberately not returned or persisted by the ingestion result.
    # Verification uses the public key held by the caller's trusted key registry.
    assert public_key.raw_payload_sha256


def test_signed_manifest_verifies_against_exact_raw_payload_and_dataset():
    payload = raw([kline(0), kline(1)])
    private_key = Ed25519PrivateKey.generate()
    result = ingest(
        payload,
        private_key=private_key,
        key_id="trusted-ingestion-key",
    )
    verify_source_dataset_manifest(
        result.source_manifest,
        dataset=result.dataset,
        trusted_public_keys={"trusted-ingestion-key": private_key.public_key()},
        raw_payload=payload,
    )


def test_rejects_modified_raw_payload_after_signing():
    payload = raw([kline(0)])
    private_key = Ed25519PrivateKey.generate()
    result = ingest(payload, private_key=private_key, key_id="trusted-ingestion-key")
    with pytest.raises(Exception, match="payload bruto"):
        verify_source_dataset_manifest(
            result.source_manifest,
            dataset=result.dataset,
            trusted_public_keys={"trusted-ingestion-key": private_key.public_key()},
            raw_payload=raw([kline(0), kline(1)]),
        )


def test_rejects_open_or_not_yet_finalized_candle():
    incomplete = raw([kline(0, close_time_offset_ms=59_999)])
    with pytest.raises(BinanceOHLCVIngestionError, match="todavía no está cerrada"):
        ingest(
            incomplete,
            captured_at=START + timedelta(minutes=1, milliseconds=59_999),
        )


def test_rejects_gaps_by_default_and_records_them_when_explicitly_allowed():
    payload = raw([kline(0), kline(2)])
    with pytest.raises(BinanceOHLCVIngestionError, match="validar o firmar"):
        ingest(payload)

    result = ingest(payload, allow_gaps=True)
    assert result.dataset.manifest.gaps == (START + timedelta(minutes=1),)
    assert result.source_manifest.gaps == result.dataset.manifest.gaps


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"not-json",
        b'{"not":"a list"}',
        b"[[1,2,3]]",
        b"[[1,2.5]]",
    ],
)
def test_rejects_invalid_payload_shapes_and_json_numbers(payload):
    with pytest.raises(BinanceOHLCVIngestionError):
        ingest(payload)


def test_rejects_mixed_symbol_and_unexpected_float_fields():
    payload = raw([kline(0)])
    with pytest.raises(BinanceOHLCVIngestionError, match="symbol"):
        ingest(payload, symbol="ETHUSDT")
    float_payload = b'[[1767225600000,100.0,"105","95","102","1",1767225659999,"1",1,"1","1","0"]]'
    with pytest.raises(BinanceOHLCVIngestionError, match="float"):
        ingest(float_payload)


def test_rejects_naive_capture_timestamp():
    with pytest.raises(BinanceOHLCVIngestionError, match="UTC"):
        ingest(raw([kline(0)]), captured_at=datetime(2026, 1, 1, 0, 5))
