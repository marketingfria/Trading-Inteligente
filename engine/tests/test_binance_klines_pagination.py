from datetime import datetime, timedelta, timezone

import pytest

from trading_engine.binance_klines_pagination import (
    BinanceKlinePaginationError,
    build_binance_klines_params,
    next_binance_klines_cursor,
)


UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)


def test_builds_bounded_binance_request_with_exclusive_end():
    params = build_binance_klines_params(
        symbol="BTCUSDT",
        interval="1m",
        cursor=START,
        requested_end=START + timedelta(minutes=10),
    )
    assert params == {
        "symbol": "BTCUSDT",
        "interval": "1m",
        "startTime": 1767225600000,
        "endTime": 1767226199999,
        "limit": 1000,
    }


def test_page_cursor_advances_without_overlapping_last_candle():
    next_cursor = next_binance_klines_cursor(
        last_open_time=START + timedelta(minutes=999),
        interval="1m",
        requested_end=START + timedelta(minutes=1200),
    )
    assert next_cursor == START + timedelta(minutes=1000)


def test_cursor_stops_at_exclusive_requested_end():
    assert next_binance_klines_cursor(
        last_open_time=START + timedelta(minutes=9),
        interval="1m",
        requested_end=START + timedelta(minutes=10),
    ) is None


def test_rejects_start_cursor_not_aligned_to_interval():
    with pytest.raises(BinanceKlinePaginationError, match="cursor.*alineado"):
        build_binance_klines_params(
            symbol="BTCUSDT",
            interval="1m",
            cursor=START + timedelta(seconds=30),
            requested_end=START + timedelta(minutes=5),
        )


def test_rejects_last_open_time_not_aligned_to_interval():
    with pytest.raises(BinanceKlinePaginationError, match="alineado"):
        next_binance_klines_cursor(
            last_open_time=START + timedelta(seconds=30),
            interval="1m",
            requested_end=START + timedelta(minutes=5),
        )


def test_rejects_last_open_time_at_or_after_exclusive_end():
    with pytest.raises(BinanceKlinePaginationError, match="anterior"):
        next_binance_klines_cursor(
            last_open_time=START + timedelta(minutes=5),
            interval="1m",
            requested_end=START + timedelta(minutes=5),
        )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"symbol": "btcusdt", "interval": "1m"},
        {"symbol": "BTCUSDT", "interval": "unsupported"},
        {"symbol": "BTCUSDT", "interval": "1m", "limit": 1001},
        {"symbol": "BTCUSDT", "interval": "1m", "limit": 0},
        {"symbol": "ABC", "interval": "1m"},
    ],
)
def test_rejects_invalid_symbol_interval_or_page_limit(kwargs):
    args = {"symbol": "BTCUSDT", "interval": "1m", "limit": 1000}
    args.update(kwargs)
    with pytest.raises(BinanceKlinePaginationError):
        build_binance_klines_params(
            **args,
            cursor=START,
            requested_end=START + timedelta(minutes=5),
        )


def test_rejects_naive_or_non_utc_timestamps():
    with pytest.raises(BinanceKlinePaginationError, match="zona horaria"):
        build_binance_klines_params(
            symbol="BTCUSDT",
            interval="1m",
            cursor=datetime(2026, 1, 1),
            requested_end=START + timedelta(minutes=5),
        )
    with pytest.raises(BinanceKlinePaginationError, match="UTC"):
        build_binance_klines_params(
            symbol="BTCUSDT",
            interval="1m",
            cursor=START.astimezone(timezone(timedelta(hours=1))),
            requested_end=START + timedelta(minutes=5),
        )


def test_rejects_non_millisecond_precision():
    with pytest.raises(BinanceKlinePaginationError, match="milisegundos"):
        build_binance_klines_params(
            symbol="BTCUSDT",
            interval="1m",
            cursor=START + timedelta(microseconds=1),
            requested_end=START + timedelta(minutes=5),
        )


def test_rejects_exclusive_end_not_aligned_to_interval():
    with pytest.raises(BinanceKlinePaginationError, match="requested_end.*alineado"):
        build_binance_klines_params(
            symbol="BTCUSDT",
            interval="1m",
            cursor=START,
            requested_end=START + timedelta(minutes=5, seconds=1),
        )
