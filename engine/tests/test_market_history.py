from datetime import datetime, timedelta, timezone
import json

import pytest

from trading_engine.market_history import (
    PublicOHLCVError,
    parse_binance_spot_klines,
)


UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)


def _row(index, *, close=None):
    opened = START + timedelta(minutes=index)
    price = str(close if close is not None else 100 + index)
    return [
        int(opened.timestamp() * 1000),
        price,
        str(Decimal(price) + Decimal("2")),
        str(Decimal(price) - Decimal("2")),
        price,
        "3.25",
        int((opened + timedelta(minutes=1) - timedelta(milliseconds=1)).timestamp() * 1000),
        "325.0",
        12,
        "1.5",
        "150.0",
        "0",
    ]


from decimal import Decimal


def _parse(rows, *, captured_at=None):
    captured = captured_at or START + timedelta(minutes=40)
    return parse_binance_spot_klines(
        json.dumps(rows, separators=(",", ":")).encode(),
        symbol="BTCUSDT",
        interval="1m",
        requested_start=START,
        requested_end=START + timedelta(minutes=max(row[0] for row in rows) // 60000 - int(START.timestamp() // 60) + 1),
        captured_at=captured,
    )


def test_parses_valid_closed_binance_klines_into_validated_dataset():
    rows = [_row(index) for index in range(34)]
    dataset = _parse(rows)
    assert len(dataset.bars) == 34
    assert dataset.manifest.source == "BINANCE_SPOT"
    assert dataset.manifest.symbol == "BTCUSDT"
    assert dataset.bars[-1].close == Decimal("133")
    assert dataset.manifest.gaps == ()


def test_rejects_open_or_not_yet_finalized_candle():
    rows = [_row(index) for index in range(34)]
    with pytest.raises(PublicOHLCVError, match="vela todavía abierta"):
        _parse(rows, captured_at=START + timedelta(minutes=33, seconds=59, milliseconds=500))


def test_rejects_gapped_candles():
    rows = [_row(index) for index in list(range(33)) + [34]]
    with pytest.raises(PublicOHLCVError, match="validación temporal"):
        _parse(rows)


def test_rejects_json_float_and_invalid_ohlc_relationships():
    rows = [_row(index) for index in range(34)]
    payload = json.dumps(rows).replace('"100"', "100.0", 1).encode()
    with pytest.raises(PublicOHLCVError, match="números JSON float"):
        parse_binance_spot_klines(
            payload,
            symbol="BTCUSDT",
            interval="1m",
            requested_start=START,
            requested_end=START + timedelta(minutes=34),
            captured_at=START + timedelta(minutes=40),
        )
    malformed = [_row(index) for index in range(34)]
    malformed[10][2] = "1"
    with pytest.raises(PublicOHLCVError, match="datos no válidos"):
        _parse(malformed)


def test_rejects_wrong_symbol_or_interval():
    rows = [_row(index) for index in range(34)]
    with pytest.raises(PublicOHLCVError):
        parse_binance_spot_klines(
            json.dumps(rows).encode(),
            symbol="btcusdt",
            interval="1m",
            requested_start=START,
            requested_end=START + timedelta(minutes=34),
            captured_at=START + timedelta(minutes=40),
        )


def _session_row(opened):
    price = "100"
    return [
        int(opened.timestamp() * 1000),
        price,
        "102",
        "98",
        price,
        "3.25",
        int((opened + timedelta(minutes=1) - timedelta(milliseconds=1)).timestamp() * 1000),
        "325.0",
        12,
        "1.5",
        "150.0",
        "0",
    ]


def test_fetches_one_closed_candle_for_current_utc_session(monkeypatch):
    from trading_engine import market_history

    server_time = START + timedelta(minutes=1, milliseconds=500)
    calls = []

    def fake_get_json(path, params=None):
        calls.append((path, params))
        if path.endswith("/time"):
            return json.dumps({"serverTime": int(server_time.timestamp() * 1000)}).encode()
        return json.dumps([_session_row(START)]).encode()

    monkeypatch.setattr(market_history, "_get_json", fake_get_json)
    dataset = market_history.fetch_public_ohlcv_session("BTCUSDT")

    assert len(dataset.bars) == 1
    assert dataset.manifest.requested_start == START
    assert dataset.manifest.requested_end == START + timedelta(minutes=1)
    assert [call[0] for call in calls] == ["/api/v3/time", "/api/v3/klines"]
    assert calls[1][1]["limit"] == 1


def test_fetches_current_utc_session_with_1439_closed_candles_in_two_pages(monkeypatch):
    from trading_engine import market_history

    server_time = START + timedelta(hours=23, minutes=59, seconds=2)
    calls = []

    def fake_get_json(path, params=None):
        calls.append((path, params))
        if path.endswith("/time"):
            return json.dumps({"serverTime": int(server_time.timestamp() * 1000)}).encode()
        first = datetime.fromtimestamp(params["startTime"] / 1000, tz=UTC)
        return json.dumps([
            _session_row(first + timedelta(minutes=index))
            for index in range(params["limit"])
        ]).encode()

    monkeypatch.setattr(market_history, "_get_json", fake_get_json)
    dataset = market_history.fetch_public_ohlcv_session("BTCUSDT")

    assert len(dataset.bars) == 1439
    assert dataset.bars[0].open_time == START
    assert dataset.bars[-1].open_time == START + timedelta(minutes=1438)
    assert [call[1]["limit"] for call in calls[1:]] == [1000, 439]
    assert calls[2][1]["startTime"] == calls[1][1]["startTime"] + 1000 * 60_000
    assert calls[1][1]["endTime"] + 1 == calls[2][1]["startTime"]


def test_rejects_incomplete_first_session_page(monkeypatch):
    from trading_engine import market_history

    server_time = START + timedelta(minutes=3, milliseconds=500)

    def fake_get_json(path, params=None):
        if path.endswith("/time"):
            return json.dumps({"serverTime": int(server_time.timestamp() * 1000)}).encode()
        return json.dumps([_session_row(START), _session_row(START + timedelta(minutes=1))]).encode()

    monkeypatch.setattr(market_history, "_get_json", fake_get_json)
    with pytest.raises(PublicOHLCVError, match="todas las velas esperadas"):
        market_history.fetch_public_ohlcv_session("BTCUSDT")


def test_rejects_second_page_failure_without_returning_partial_session(monkeypatch):
    from trading_engine import market_history

    server_time = START + timedelta(hours=23, minutes=59, seconds=2)

    def fake_get_json(path, params=None):
        if path.endswith("/time"):
            return json.dumps({"serverTime": int(server_time.timestamp() * 1000)}).encode()
        if params["startTime"] > int(START.timestamp() * 1000):
            raise OSError("simulated network failure")
        first = datetime.fromtimestamp(params["startTime"] / 1000, tz=UTC)
        return json.dumps([
            _session_row(first + timedelta(minutes=index))
            for index in range(params["limit"])
        ]).encode()

    monkeypatch.setattr(market_history, "_get_json", fake_get_json)
    with pytest.raises(PublicOHLCVError, match="adquirir y validar"):
        market_history.fetch_public_ohlcv_session("BTCUSDT")


@pytest.mark.parametrize(
    "indexes",
    [
        [0, 0, 2],  # duplicate open time
        [1, 0, 2],  # out-of-order open times
    ],
)
def test_session_acquisition_rejects_duplicate_or_out_of_order_candles(monkeypatch, indexes):
    from trading_engine import market_history

    server_time = START + timedelta(minutes=3, milliseconds=500)

    def fake_get_json(path, params=None):
        if path.endswith("/time"):
            return json.dumps({"serverTime": int(server_time.timestamp() * 1000)}).encode()
        return json.dumps([_session_row(START + timedelta(minutes=i)) for i in indexes]).encode()

    monkeypatch.setattr(market_history, "_get_json", fake_get_json)
    with pytest.raises(PublicOHLCVError):
        market_history.fetch_public_ohlcv_session("BTCUSDT")


def test_session_acquisition_rejects_when_utc_day_has_no_closed_candle(monkeypatch):
    from trading_engine import market_history

    server_time = START + timedelta(seconds=30)

    def fake_get_json(path, params=None):
        assert path.endswith("/time")
        return json.dumps({"serverTime": int(server_time.timestamp() * 1000)}).encode()

    monkeypatch.setattr(market_history, "_get_json", fake_get_json)
    with pytest.raises(PublicOHLCVError, match="todavía no contiene velas cerradas"):
        market_history.fetch_public_ohlcv_session("BTCUSDT")
