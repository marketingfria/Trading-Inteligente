from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trading_engine.ohlcv import OHLCVBar, validate_ohlcv_dataset
from trading_engine.session_vwap import (
    SessionVWAPError,
    calculate_session_vwap,
)


UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)
CAPTURED = START + timedelta(minutes=3, milliseconds=500)


def _bar(index, *, high, low, close, volume, session_start=START):
    opened = session_start + timedelta(minutes=index)
    return OHLCVBar(
        symbol="BTCUSDT",
        interval="1m",
        open_time=opened,
        close_time=opened + timedelta(minutes=1) - timedelta(milliseconds=1),
        open=Decimal(str(close)),
        high=Decimal(str(high)),
        low=Decimal(str(low)),
        close=Decimal(str(close)),
        volume=Decimal(str(volume)),
        source="BINANCE_SPOT",
        ingested_at=CAPTURED,
        is_closed=True,
    )


def _dataset(bars, *, end=CAPTURED.replace(second=0, microsecond=0), allow_gaps=False):
    return validate_ohlcv_dataset(
        bars,
        requested_start=START,
        requested_end=end,
        captured_at=CAPTURED,
        allow_gaps=allow_gaps,
    )


def test_session_vwap_uses_typical_price_and_base_volume_with_decimal():
    bars = (
        _bar(0, high=12, low=6, close=9, volume=2),
        _bar(1, high=15, low=9, close=12, volume=1),
        _bar(2, high=18, low=12, close=15, volume=1),
    )
    result = calculate_session_vwap(_dataset(bars))

    assert result.symbol == "BTCUSDT"
    assert result.session_start == START
    assert result.candle_count == 3
    assert result.base_volume == Decimal("4")
    assert result.value == Decimal("11.25")
    assert result.last_candle_close == bars[-1].close_time
    assert isinstance(result.value, Decimal)


def test_session_vwap_rejects_zero_total_base_volume():
    bars = tuple(
        _bar(i, high=12, low=6, close=9, volume=0)
        for i in range(3)
    )
    with pytest.raises(SessionVWAPError, match="volumen base total"):
        calculate_session_vwap(_dataset(bars))


def test_session_vwap_rejects_incomplete_session():
    bars = (
        _bar(0, high=12, low=6, close=9, volume=2),
        _bar(1, high=12, low=6, close=9, volume=2),
    )
    with pytest.raises(SessionVWAPError, match="todas las velas cerradas esperadas"):
        calculate_session_vwap(_dataset(bars))


def test_session_vwap_rejects_dataset_with_gap():
    bars = (
        _bar(0, high=12, low=6, close=9, volume=2),
        _bar(2, high=12, low=6, close=9, volume=2),
    )
    dataset = _dataset(bars, allow_gaps=True)
    with pytest.raises(SessionVWAPError, match="continuas y sin huecos"):
        calculate_session_vwap(dataset)


def test_session_vwap_rejects_non_midnight_session_start():
    shifted_start = START + timedelta(minutes=1)
    bars = tuple(
        _bar(i, high=12, low=6, close=9, volume=2, session_start=shifted_start)
        for i in range(3)
    )
    dataset = validate_ohlcv_dataset(
        bars,
        requested_start=shifted_start,
        requested_end=shifted_start + timedelta(minutes=3),
        captured_at=START + timedelta(minutes=4, milliseconds=500),
    )
    with pytest.raises(SessionVWAPError, match="00:00 UTC"):
        calculate_session_vwap(dataset)
