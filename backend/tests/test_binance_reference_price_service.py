import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.services.binance_reference_price_service import (
    BinanceReferencePriceService,
    BinanceReferencePriceSourceError,
    BinanceReferencePriceStale,
)


NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
TIMESTAMP_MS = int(NOW.timestamp() * 1000)


def _bytes(payload):
    return json.dumps(payload).encode()


def _service(reference=None, calculation=None, *, clock=lambda: NOW):
    if reference is None:
        reference = {
            "symbol": "BTCUSDT",
            "referencePrice": "91234.12000000",
            "timestamp": TIMESTAMP_MS,
        }
    if calculation is None:
        calculation = {
            "symbol": "BTCUSDT",
            "calculationType": "ARITHMETIC_MEAN",
            "bucketCount": 10,
            "bucketWidthMs": 1000,
        }
    return BinanceReferencePriceService(
        reference_fetcher=lambda symbol: _bytes(reference),
        calculation_fetcher=lambda symbol: _bytes(calculation),
        clock=clock,
    )


def test_returns_reference_price_and_arithmetic_mean_metadata():
    result = _service().get_reference("btcusdt")
    assert result.symbol == "BTCUSDT"
    assert result.price == Decimal("91234.12000000")
    assert result.source_timestamp == NOW
    assert result.age_seconds == Decimal("0")
    assert result.calculation.calculation_type == "ARITHMETIC_MEAN"
    assert result.calculation.bucket_count == 10
    assert result.calculation.bucket_width_ms == 1000


def test_returns_external_calculation_metadata():
    result = _service(calculation={
        "symbol": "BTCUSDT",
        "calculationType": "EXTERNAL",
        "externalCalculationId": 3,
    }).get_reference("BTCUSDT")
    assert result.calculation.calculation_type == "EXTERNAL"
    assert result.calculation.external_calculation_id == 3


@pytest.mark.parametrize("payload", [
    {"code": -2043, "msg": "This symbol doesn't have a reference price."},
    {"symbol": "BTCUSDT", "referencePrice": None, "timestamp": TIMESTAMP_MS},
])
def test_no_reference_price_returns_none(payload):
    assert _service(reference=payload).get_reference("BTCUSDT") is None


@pytest.mark.parametrize("payload", [
    [],
    {"symbol": "ETHUSDT", "referencePrice": "1", "timestamp": TIMESTAMP_MS},
    {"symbol": "BTCUSDT", "timestamp": TIMESTAMP_MS},
    {"symbol": "BTCUSDT", "referencePrice": "NaN", "timestamp": TIMESTAMP_MS},
    {"symbol": "BTCUSDT", "referencePrice": "Infinity", "timestamp": TIMESTAMP_MS},
    {"symbol": "BTCUSDT", "referencePrice": "0", "timestamp": TIMESTAMP_MS},
    {"symbol": "BTCUSDT", "referencePrice": "-1", "timestamp": TIMESTAMP_MS},
    {"symbol": "BTCUSDT", "referencePrice": "1", "timestamp": "bad"},
    {"symbol": "BTCUSDT", "referencePrice": "1", "timestamp": 10**30},
])
def test_rejects_malformed_or_nonpositive_reference(payload):
    with pytest.raises(BinanceReferencePriceSourceError):
        _service(reference=payload).get_reference("BTCUSDT")


def test_rejects_stale_reference():
    old = int((NOW - timedelta(seconds=6)).timestamp() * 1000)
    payload = {"symbol": "BTCUSDT", "referencePrice": "1", "timestamp": old}
    with pytest.raises(BinanceReferencePriceStale):
        _service(reference=payload).get_reference("BTCUSDT")


def test_rejects_reference_too_far_in_future():
    future = int((NOW + timedelta(seconds=3)).timestamp() * 1000)
    payload = {"symbol": "BTCUSDT", "referencePrice": "1", "timestamp": future}
    with pytest.raises(BinanceReferencePriceStale):
        _service(reference=payload).get_reference("BTCUSDT")


@pytest.mark.parametrize("calculation", [
    {"symbol": "BTCUSDT", "calculationType": "UNKNOWN"},
    {"symbol": "ETHUSDT", "calculationType": "EXTERNAL", "externalCalculationId": 3},
    {"symbol": "BTCUSDT", "calculationType": "EXTERNAL", "externalCalculationId": True},
    {"symbol": "BTCUSDT", "calculationType": "ARITHMETIC_MEAN", "bucketCount": 0, "bucketWidthMs": 1000},
    {"symbol": "BTCUSDT", "calculationType": "ARITHMETIC_MEAN", "bucketCount": 10, "bucketWidthMs": False},
])
def test_rejects_unknown_or_malformed_calculation_metadata(calculation):
    with pytest.raises(BinanceReferencePriceSourceError):
        _service(calculation=calculation).get_reference("BTCUSDT")


def test_does_not_query_calculation_when_reference_is_null():
    calls = []
    reference = _bytes({
        "symbol": "BTCUSDT", "referencePrice": None, "timestamp": TIMESTAMP_MS
    })
    service = BinanceReferencePriceService(
        reference_fetcher=lambda symbol: reference,
        calculation_fetcher=lambda symbol: calls.append(symbol) or b"{}",
        clock=lambda: NOW,
    )
    assert service.get_reference("BTCUSDT") is None
    assert calls == []


@pytest.mark.parametrize("symbol", ["", "BTC-USDT", "BTC", "x" * 21])
def test_rejects_invalid_symbol(symbol):
    with pytest.raises(BinanceReferencePriceSourceError):
        _service().get_reference(symbol)
