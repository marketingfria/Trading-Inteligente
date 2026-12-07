import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.services.binance_average_price_service import (
    BinanceAveragePriceService,
    BinanceAveragePriceSourceError,
    BinanceAveragePriceStale,
    BinanceAveragePriceWindowMismatch,
)


NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
CLOSE_MS = int(NOW.timestamp() * 1000)


def _service(payload=None, *, clock=lambda: NOW):
    if payload is None:
        payload = {
            "mins": 5,
            "price": "91234.12000000",
            "closeTime": CLOSE_MS,
        }
    raw = json.dumps(payload).encode()
    return BinanceAveragePriceService(fetcher=lambda symbol: raw, clock=clock)


def test_returns_decimal_reference_only_for_exact_window():
    result = _service().get_reference("btcusdt", required_interval_minutes=5)
    assert result.symbol == "BTCUSDT"
    assert result.price == Decimal("91234.12000000")
    assert result.interval_minutes == 5
    assert result.source_close_time == NOW
    assert result.age_seconds == Decimal("0")


def test_rejects_window_mismatch_instead_of_substituting_another_average():
    with pytest.raises(BinanceAveragePriceWindowMismatch):
        _service().get_reference("BTCUSDT", required_interval_minutes=1)


@pytest.mark.parametrize("payload", [
    [],
    {"mins": 5, "closeTime": CLOSE_MS},
    {"mins": True, "price": "1", "closeTime": CLOSE_MS},
    {"mins": 5, "price": "NaN", "closeTime": CLOSE_MS},
    {"mins": 5, "price": "Infinity", "closeTime": CLOSE_MS},
    {"mins": 5, "price": "0", "closeTime": CLOSE_MS},
    {"mins": 5, "price": "-1", "closeTime": CLOSE_MS},
    {"mins": 5, "price": "1", "closeTime": "invalid"},
    {"mins": 5, "price": "1", "closeTime": 10**30},
])
def test_rejects_malformed_or_nonpositive_reference(payload):
    with pytest.raises(BinanceAveragePriceSourceError):
        _service(payload).get_reference("BTCUSDT", required_interval_minutes=5)


def test_rejects_stale_source_timestamp():
    stale = int((NOW - timedelta(seconds=11)).timestamp() * 1000)
    with pytest.raises(BinanceAveragePriceStale):
        _service({"mins": 5, "price": "1", "closeTime": stale}).get_reference(
            "BTCUSDT", required_interval_minutes=5
        )


def test_rejects_timestamp_too_far_in_future():
    future = int((NOW + timedelta(seconds=3)).timestamp() * 1000)
    with pytest.raises(BinanceAveragePriceStale):
        _service({"mins": 5, "price": "1", "closeTime": future}).get_reference(
            "BTCUSDT", required_interval_minutes=5
        )


def test_accepts_timestamp_within_future_tolerance():
    future = int((NOW + timedelta(seconds=1)).timestamp() * 1000)
    result = _service({"mins": 5, "price": "1", "closeTime": future}).get_reference(
        "BTCUSDT", required_interval_minutes=5
    )
    assert result.age_seconds == Decimal("-1.0")


@pytest.mark.parametrize("symbol,interval", [
    ("", 5),
    ("BTCUSDT", 0),
    ("BTCUSDT", -1),
    ("BTCUSDT", True),
    ("BTC-USDT", 5),
])
def test_rejects_invalid_symbol_or_required_interval(symbol, interval):
    with pytest.raises(BinanceAveragePriceSourceError):
        _service().get_reference(symbol, required_interval_minutes=interval)


def test_does_not_call_exchange_when_fetcher_is_injected():
    calls = []
    raw = json.dumps({"mins": 5, "price": "1", "closeTime": CLOSE_MS}).encode()
    service = BinanceAveragePriceService(
        fetcher=lambda symbol: calls.append(symbol) or raw,
        clock=lambda: NOW,
    )
    service.get_reference("BTCUSDT", required_interval_minutes=5)
    assert calls == ["BTCUSDT"]
