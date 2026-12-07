import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.services.binance_last_trade_service import (
    BinanceLastTradeService,
    BinanceLastTradeSourceError,
    BinanceLastTradeStale,
)


NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
TIME_MS = int(NOW.timestamp() * 1000)


def _service(trades=None, *, clock=lambda: NOW):
    if trades is None:
        trades = [{"id": 123, "price": "91234.12000000", "time": TIME_MS}]
    raw = json.dumps(trades).encode()
    return BinanceLastTradeService(fetcher=lambda symbol: raw, clock=clock)


def test_returns_last_trade_as_decimal_snapshot():
    result = _service().get_last_trade("btcusdt")
    assert result.symbol == "BTCUSDT"
    assert result.price == Decimal("91234.12000000")
    assert result.trade_id == 123
    assert result.source_timestamp == NOW
    assert result.received_at == NOW
    assert result.age_seconds == Decimal("0")


@pytest.mark.parametrize("trades", [
    {},
    [],
    [{"id": 1, "price": "1", "time": TIME_MS}, {"id": 2, "price": "2", "time": TIME_MS}],
    ["not-an-object"],
    [{"id": True, "price": "1", "time": TIME_MS}],
    [{"id": -1, "price": "1", "time": TIME_MS}],
    [{"id": 1, "price": "NaN", "time": TIME_MS}],
    [{"id": 1, "price": "Infinity", "time": TIME_MS}],
    [{"id": 1, "price": "0", "time": TIME_MS}],
    [{"id": 1, "price": "-1", "time": TIME_MS}],
    [{"id": 1, "price": "1", "time": "invalid"}],
    [{"id": 1, "price": "1", "time": 10**30}],
])
def test_rejects_malformed_or_nonpositive_trade(trades):
    with pytest.raises(BinanceLastTradeSourceError):
        _service(trades).get_last_trade("BTCUSDT")


def test_rejects_stale_trade():
    old = int((NOW - timedelta(seconds=6)).timestamp() * 1000)
    with pytest.raises(BinanceLastTradeStale):
        _service([{"id": 1, "price": "1", "time": old}]).get_last_trade("BTCUSDT")


def test_rejects_trade_too_far_in_future():
    future = int((NOW + timedelta(seconds=3)).timestamp() * 1000)
    with pytest.raises(BinanceLastTradeStale):
        _service([{"id": 1, "price": "1", "time": future}]).get_last_trade("BTCUSDT")


def test_accepts_trade_within_future_tolerance():
    future = int((NOW + timedelta(seconds=1)).timestamp() * 1000)
    result = _service([{"id": 1, "price": "1", "time": future}]).get_last_trade("BTCUSDT")
    assert result.age_seconds == Decimal("-1.0")


@pytest.mark.parametrize("symbol", ["", "BTC", "BTC-USDT", "x" * 21])
def test_rejects_invalid_symbol(symbol):
    with pytest.raises(BinanceLastTradeSourceError):
        _service().get_last_trade(symbol)
