import json
from datetime import datetime, timedelta, timezone

import pytest

from trading_engine.market_data import MarketDataError, parse_ticker_message


def _event(now, **overrides):
    payload = {
        "e": "24hrTicker",
        "E": int(now.timestamp() * 1000),
        "s": "BTCUSDT",
        "b": "65000.12000000",
        "a": "65000.13000000",
        "c": "65000.12500000",
    }
    payload.update(overrides)
    return json.dumps({"stream": "btcusdt@ticker", "data": payload})


def test_accepts_fresh_public_ticker_and_preserves_decimal_precision():
    now = datetime.now(timezone.utc)
    result = parse_ticker_message(_event(now), "BTCUSDT", received_at=now)
    assert result["status"] == "FRESH"
    assert result["provider"] == "BINANCE_SPOT"
    assert result["symbol"] == "BTCUSDT"
    assert result["bid"] == "65000.12000000"
    assert result["ask"] == "65000.13000000"
    assert result["last"] == "65000.12500000"
    assert result["age_ms"] == 0


@pytest.mark.parametrize(
    "overrides",
    [
        {"s": "ETHUSDT"},
        {"b": "0"},
        {"a": "NaN"},
        {"c": "Infinity"},
        {"b": "65001", "a": "65000"},
        {"E": True},
    ],
)
def test_rejects_invalid_ticker_payloads(overrides):
    now = datetime.now(timezone.utc)
    with pytest.raises(MarketDataError):
        parse_ticker_message(_event(now, **overrides), "BTCUSDT", received_at=now)


def test_rejects_stale_and_future_market_events():
    now = datetime.now(timezone.utc)
    stale = now - timedelta(seconds=30)
    future = now + timedelta(seconds=10)
    with pytest.raises(MarketDataError, match="obsoleta"):
        parse_ticker_message(_event(stale), "BTCUSDT", received_at=now)
    with pytest.raises(MarketDataError, match="adelantado"):
        parse_ticker_message(_event(future), "BTCUSDT", received_at=now)


def test_rejects_invalid_symbol_and_non_object_json():
    now = datetime.now(timezone.utc)
    with pytest.raises(MarketDataError):
        parse_ticker_message(_event(now), "BTC/USDT", received_at=now)
    with pytest.raises(MarketDataError):
        parse_ticker_message('["not", "an", "event"]', "BTCUSDT", received_at=now)
