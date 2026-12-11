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
