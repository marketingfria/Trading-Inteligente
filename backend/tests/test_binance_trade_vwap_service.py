import json
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.services.binance_trade_vwap_service import (
    BinanceTradeVwapIncomplete,
    BinanceTradeVwapService,
    BinanceTradeVwapSourceError,
)


NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
END_MS = int(NOW.timestamp() * 1000)


def _trade(agg_id, price, qty, time=END_MS):
    return {"a": agg_id, "p": str(price), "q": str(qty), "T": time}


def _service(pages, *, page_size=1000, max_pages=10):
    calls = []

    def fetcher(symbol, start_or_id, end_time):
        calls.append((symbol, start_or_id, end_time))
        return json.dumps(pages.pop(0)).encode()

    return BinanceTradeVwapService(
        fetcher=fetcher, clock=lambda: NOW, page_size=page_size, max_pages=max_pages
    ), calls


def test_calculates_exact_window_volume_weighted_average():
    service, calls = _service([[
        _trade(1, "10", "2", END_MS - 1000),
        _trade(2, "20", "1", END_MS),
    ]])
    result = service.get_reference("BTCUSDT", required_interval_minutes=5)
    assert result.price == Decimal(40) / Decimal(3)
    assert result.trade_count == 2
    assert result.base_quantity == Decimal("3")
    assert result.quote_quantity == Decimal("40")
    assert result.interval_minutes == 5
    assert result.window_end == NOW
    assert calls == [("BTCUSDT", END_MS - 300000, END_MS)]


def test_paginates_when_first_page_is_full():
    first = [_trade(i, "2", "1", END_MS - 1000) for i in range(1, 4)]
    second = [_trade(4, "4", "1", END_MS)]
    service, calls = _service([first, second], page_size=3)
    result = service.get_reference("BTCUSDT", required_interval_minutes=1)
    assert result.price == Decimal("2.5")
    assert result.trade_count == 4
    assert calls[1] == ("BTCUSDT", 4, None)


def test_empty_window_fails_closed():
    service, _ = _service([[]])
    with pytest.raises(BinanceTradeVwapIncomplete):
        service.get_reference("BTCUSDT", required_interval_minutes=1)


def test_fails_when_page_limit_prevents_complete_window():
    first = [_trade(i, "2", "1") for i in range(1, 4)]
    service, _ = _service([first], page_size=3, max_pages=1)
    with pytest.raises(BinanceTradeVwapIncomplete):
        service.get_reference("BTCUSDT", required_interval_minutes=1)


@pytest.mark.parametrize("trades", [
    [{"a": True, "p": "1", "q": "1", "T": END_MS}],
    [{"a": 1, "p": "NaN", "q": "1", "T": END_MS}],
    [{"a": 1, "p": "1", "q": "0", "T": END_MS}],
    [{"a": 1, "p": "1", "q": "1", "T": "bad"}],
    [{"a": 1, "p": "1", "q": "1", "T": END_MS + 1}, {"a": 2, "p": "1", "q": "1", "T": END_MS}],
])
def test_rejects_malformed_or_out_of_order_trade_data(trades):
    service, _ = _service([trades])
    with pytest.raises(BinanceTradeVwapSourceError):
        service.get_reference("BTCUSDT", required_interval_minutes=1)


@pytest.mark.parametrize("symbol,interval", [
    ("", 1), ("BTC-USDT", 1), ("BTCUSDT", 0), ("BTCUSDT", -1),
    ("BTCUSDT", True), ("BTCUSDT", 1441),
])
def test_rejects_invalid_symbol_or_window(symbol, interval):
    service, _ = _service([[]])
    with pytest.raises(BinanceTradeVwapSourceError):
        service.get_reference(symbol, required_interval_minutes=interval)
