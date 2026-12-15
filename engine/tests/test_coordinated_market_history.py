from datetime import datetime, timezone

import pytest

from trading_engine.coordinated_market_history import (
    CoordinatedCaptureError,
    build_coordinated_ohlcv_windows,
)


def test_builds_five_timeframe_windows_from_one_exchange_timestamp():
    server_ms = 1_797_000_123_456
    windows = build_coordinated_ohlcv_windows(server_ms)

    assert [item.interval for item in windows] == ["1m", "5m", "15m", "1h", "4h"]
    assert len({item.captured_at for item in windows}) == 1
    assert all(item.captured_at == datetime.fromtimestamp(server_ms / 1000, tz=timezone.utc) for item in windows)
    for item in windows:
        duration_ms = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}[item.interval]
        start_ms = int(item.requested_start.timestamp() * 1000)
        end_ms = int(item.requested_end.timestamp() * 1000)
        assert start_ms % duration_ms == 0
        assert end_ms % duration_ms == 0
        assert end_ms - start_ms == duration_ms * 500
        assert item.requested_end <= item.captured_at


def test_each_interval_has_its_own_last_closed_boundary():
    server_ms = 1_797_000_123_456
    windows = {item.interval: item for item in build_coordinated_ohlcv_windows(server_ms)}

    assert windows["1m"].requested_end != windows["5m"].requested_end
    assert windows["5m"].requested_end != windows["15m"].requested_end
    assert windows["1m"].captured_at == windows["15m"].captured_at == windows["1h"].captured_at == windows["4h"].captured_at


@pytest.mark.parametrize("server_ms", [0, -1, True, 1.5, "123"])
def test_rejects_invalid_server_timestamp(server_ms):
    with pytest.raises(CoordinatedCaptureError):
        build_coordinated_ohlcv_windows(server_ms)


@pytest.mark.parametrize("intervals", [(), ("1m", "1m"), ("2h",), ["1m", "5m"]])
def test_rejects_invalid_interval_selection(intervals):
    with pytest.raises(CoordinatedCaptureError):
        build_coordinated_ohlcv_windows(1_797_000_123_456, intervals=intervals)


@pytest.mark.parametrize("limit", [True, 33, 501, 1.5])
def test_rejects_window_outside_supported_bounds(limit):
    with pytest.raises(CoordinatedCaptureError):
        build_coordinated_ohlcv_windows(1_797_000_123_456, limit=limit)
