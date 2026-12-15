from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trading_engine.market_context import (
    MarketContextError,
    calculate_volume_and_range_context,
)
from trading_engine.ohlcv import OHLCVBar


UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)


def _bars(count=21, *, volumes=None, closes=None):
    volumes = volumes or [Decimal("1")] * count
    closes = closes or [Decimal(100 + index) for index in range(count)]
    result = []
    for index in range(count):
        opened = START + timedelta(minutes=index)
        close = Decimal(closes[index])
        result.append(OHLCVBar(
            symbol="BTCUSDT",
            interval="1m",
            open_time=opened,
            close_time=opened + timedelta(minutes=1) - timedelta(milliseconds=1),
            open=close,
            high=close + Decimal("1"),
            low=close - Decimal("1"),
            close=close,
            volume=Decimal(volumes[index]),
            source="BINANCE_SPOT",
            ingested_at=opened + timedelta(minutes=1),
        ))
    return tuple(result)


def test_volume_and_range_require_21_closed_candles():
    result = calculate_volume_and_range_context(_bars(20))
    assert result == {
        "volume_base_last": None,
        "volume_base_sma20_previous": None,
        "relative_volume20": None,
        "volume_status": "INSUFFICIENT_HISTORY",
        "range_high20": None,
        "range_low20": None,
        "range_position": "INSUFFICIENT_HISTORY",
    }


def test_relative_volume_uses_previous_20_only_and_exact_decimal_ratio():
    volumes = [Decimal(index) for index in range(1, 21)] + [Decimal("42")]
    result = calculate_volume_and_range_context(_bars(21, volumes=volumes))
    assert result["volume_base_last"] == "42"
    assert result["volume_base_sma20_previous"] == "10.5"
    assert result["relative_volume20"] == "4"
    assert result["volume_status"] == "READY"


def test_zero_previous_baseline_returns_null_ratio_without_division():
    result = calculate_volume_and_range_context(
        _bars(21, volumes=[Decimal("0")] * 20 + [Decimal("5")])
    )
    assert result["volume_base_sma20_previous"] == "0"
    assert result["relative_volume20"] is None
    assert result["volume_status"] == "NO_BASELINE_VOLUME"


def test_zero_current_volume_with_positive_baseline_has_zero_ratio():
    result = calculate_volume_and_range_context(
        _bars(21, volumes=[Decimal("2")] * 20 + [Decimal("0")])
    )
    assert result["relative_volume20"] == "0"
    assert result["volume_status"] == "READY"


def test_prior_range_excludes_the_candle_being_evaluated():
    bars = list(_bars(21))
    latest = bars[-1]
    bars[-1] = OHLCVBar(
        symbol=latest.symbol, interval=latest.interval,
        open_time=latest.open_time, close_time=latest.close_time,
        open=Decimal("500"), high=Decimal("501"), low=Decimal("499"),
        close=Decimal("500"), volume=latest.volume,
        source=latest.source, ingested_at=latest.ingested_at,
    )
    result = calculate_volume_and_range_context(tuple(bars))
    assert result["range_high20"] == "120"
    assert result["range_low20"] == "99"
    assert result["range_position"] == "CLOSE_ABOVE_PRIOR_RANGE"


@pytest.mark.parametrize("close,expected", [
    ("120", "INSIDE_PRIOR_RANGE"),
    ("99", "INSIDE_PRIOR_RANGE"),
    ("98", "CLOSE_BELOW_PRIOR_RANGE"),
])
def test_range_break_requires_strict_close_outside_previous_extremes(close, expected):
    bars = list(_bars(21))
    latest = bars[-1]
    value = Decimal(close)
    bars[-1] = OHLCVBar(
        symbol=latest.symbol, interval=latest.interval,
        open_time=latest.open_time, close_time=latest.close_time,
        open=value, high=value + 1, low=value - 1, close=value,
        volume=latest.volume, source=latest.source, ingested_at=latest.ingested_at,
    )
    assert calculate_volume_and_range_context(tuple(bars))["range_position"] == expected


def test_rejects_mixed_symbols_or_duplicate_candles():
    bars = list(_bars(21))
    latest = bars[-1]
    bars[-1] = OHLCVBar(
        symbol="ETHUSDT", interval=latest.interval,
        open_time=latest.open_time, close_time=latest.close_time,
        open=latest.open, high=latest.high, low=latest.low, close=latest.close,
        volume=latest.volume, source=latest.source, ingested_at=latest.ingested_at,
    )
    with pytest.raises(MarketContextError, match="símbolo"):
        calculate_volume_and_range_context(tuple(bars))
    bars = list(_bars(21))
    bars[-1] = bars[-2]
    with pytest.raises(MarketContextError, match="ordenadas"):
        calculate_volume_and_range_context(tuple(bars))



@pytest.mark.parametrize(
    "latest_volume,expected_ratio",
    [
        (Decimal("0.5"), "0.5"),
        (Decimal("4"), "4"),
    ],
)
def test_range_break_is_reported_independently_from_relative_volume(
    latest_volume, expected_ratio
):
    volumes = [Decimal("1")] * 20 + [latest_volume]
    closes = [Decimal(100 + index) for index in range(20)] + [Decimal("121")]
    result = calculate_volume_and_range_context(
        _bars(21, volumes=volumes, closes=closes)
    )
    assert result["range_position"] == "CLOSE_ABOVE_PRIOR_RANGE"
    assert result["relative_volume20"] == expected_ratio
