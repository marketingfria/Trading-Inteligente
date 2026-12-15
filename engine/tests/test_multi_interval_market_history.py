from datetime import datetime, timedelta, timezone
import json

import pytest

from trading_engine.market_history import PublicOHLCVError, fetch_public_ohlcv_multi_interval


UTC = timezone.utc
SERVER_TIME = datetime(2026, 1, 3, 12, 34, 56, 789000, tzinfo=UTC)
SERVER_MS = int(SERVER_TIME.timestamp() * 1000)
DURATION_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}


def _rows(params, *, count=None):
    interval = params["interval"]
    step = DURATION_MS[interval]
    total = params["limit"] if count is None else count
    start = datetime.fromtimestamp(params["startTime"] / 1000, tz=UTC)
    rows = []
    for index in range(total):
        opened = start + timedelta(milliseconds=step * index)
        price = str(100 + index)
        rows.append([
            int(opened.timestamp() * 1000),
            price,
            str(102 + index),
            str(98 + index),
            price,
            "1.25",
            int(opened.timestamp() * 1000) + step - 1,
            "125.0",
            5,
            "0.5",
            "50.0",
            "0",
        ])
    return json.dumps(rows, separators=(",", ":")).encode()


def test_fetches_all_intervals_with_one_server_clock_and_independent_windows(monkeypatch):
    from trading_engine import market_history

    calls = []

    def fake_get_json(path, params=None):
        calls.append((path, params))
        if path.endswith("/time"):
            return json.dumps({"serverTime": SERVER_MS}).encode()
        return _rows(params)

    monkeypatch.setattr(market_history, "_get_json", fake_get_json)
    datasets = fetch_public_ohlcv_multi_interval("BTCUSDT", limit=34)

    assert len(datasets) == 5
    assert [dataset.manifest.interval for dataset in datasets] == ["1m", "5m", "15m", "1h", "4h"]
    assert all(len(dataset.bars) == 34 for dataset in datasets)
    assert len({dataset.manifest.captured_at for dataset in datasets}) == 1
    assert datasets[0].manifest.captured_at == SERVER_TIME
    assert [path for path, _ in calls] == [
        "/api/v3/time",
        "/api/v3/klines",
        "/api/v3/klines",
        "/api/v3/klines",
        "/api/v3/klines",
        "/api/v3/klines",
    ]
    assert [params["interval"] for path, params in calls[1:]] == ["1m", "5m", "15m", "1h", "4h"]
    for path, params in calls[1:]:
        assert params["limit"] == 34
        assert params["endTime"] == params["startTime"] + DURATION_MS[params["interval"]] * 34 - 1


def test_rejects_batch_when_any_interval_has_missing_candles(monkeypatch):
    from trading_engine import market_history

    def fake_get_json(path, params=None):
        if path.endswith("/time"):
            return json.dumps({"serverTime": SERVER_MS}).encode()
        if params["interval"] == "5m":
            return _rows(params, count=params["limit"] - 1)
        return _rows(params)

    monkeypatch.setattr(market_history, "_get_json", fake_get_json)
    with pytest.raises(PublicOHLCVError, match="no contiene todas las velas esperadas"):
        fetch_public_ohlcv_multi_interval("BTCUSDT", limit=34)


def test_does_not_return_partial_batch_when_second_interval_fails(monkeypatch):
    from trading_engine import market_history

    calls = []

    def fake_get_json(path, params=None):
        calls.append(path)
        if path.endswith("/time"):
            return json.dumps({"serverTime": SERVER_MS}).encode()
        if params["interval"] == "5m":
            raise OSError("simulated network outage")
        return _rows(params)

    monkeypatch.setattr(market_history, "_get_json", fake_get_json)
    with pytest.raises(PublicOHLCVError, match="lote multitemporal completo"):
        fetch_public_ohlcv_multi_interval("BTCUSDT", limit=34)
    assert calls == ["/api/v3/time", "/api/v3/klines", "/api/v3/klines"]


def test_rejects_invalid_batch_arguments_before_market_requests(monkeypatch):
    from trading_engine import market_history

    def unexpected_request(*args, **kwargs):
        pytest.fail("No debe realizarse ninguna petición con argumentos inválidos.")

    monkeypatch.setattr(market_history, "_get_json", unexpected_request)
    with pytest.raises(PublicOHLCVError):
        fetch_public_ohlcv_multi_interval("btcusdt", limit=34)
    with pytest.raises(PublicOHLCVError):
        fetch_public_ohlcv_multi_interval("BTCUSDT", intervals=("1m", "1m"), limit=34)
    with pytest.raises(PublicOHLCVError):
        fetch_public_ohlcv_multi_interval("BTCUSDT", limit=33)
