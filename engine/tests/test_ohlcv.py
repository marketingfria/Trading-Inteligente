from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trading_engine.ohlcv import (
    OHLCVBar,
    OHLCVValidationError,
    validate_ohlcv_dataset,
)


UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)
CAPTURED = START + timedelta(days=1)


def bar(offset=0, **changes):
    values = {
        "symbol": "BTCUSDT",
        "interval": "1m",
        "open_time": START + timedelta(minutes=offset),
        "close_time": START + timedelta(minutes=offset, seconds=59, milliseconds=999),
        "open": Decimal("100"),
        "high": Decimal("105"),
        "low": Decimal("95"),
        "close": Decimal("102"),
        "volume": Decimal("1.25"),
        "source": "fixture-v1",
        "ingested_at": CAPTURED,
    }
    values.update(changes)
    return OHLCVBar(**values)


def validate(items, **kwargs):
    return validate_ohlcv_dataset(
        items,
        requested_start=START,
        requested_end=START + timedelta(minutes=10),
        captured_at=CAPTURED,
        **kwargs,
    )


def test_valid_dataset_has_stable_manifest_hash():
    first = validate([bar(0), bar(1)])
    second = validate([bar(0), bar(1)])
    assert first.manifest.bar_count == 2
    assert len(first.manifest.content_sha256) == 64
    assert first.manifest.content_sha256 == second.manifest.content_sha256
    assert first.manifest.gaps == ()


def test_manifest_hash_changes_when_ohlcv_content_changes():
    original = validate([bar(0), bar(1)])
    modified = validate([bar(0), bar(1, volume=Decimal("1.26"))])

    assert original.manifest.content_sha256 != modified.manifest.content_sha256


@pytest.mark.parametrize(
    "changes",
    [
        {"open": 100.0},
        {"open": Decimal("0")},
        {"volume": Decimal("-0.1")},
        {"low": Decimal("101")},
        {"high": Decimal("101")},
        {"close_time": START},
        {"close_time": START + timedelta(minutes=1)},
        {"is_closed": False},
        {"open_time": datetime(2026, 1, 1)},
    ],
)
def test_rejects_invalid_bar_fields(changes):
    with pytest.raises(OHLCVValidationError):
        bar(**changes)


def test_rejects_non_utc_timestamp():
    non_utc = timezone(timedelta(hours=2))
    with pytest.raises(OHLCVValidationError, match="UTC"):
        bar(open_time=START.astimezone(non_utc))


def test_rejects_duplicate_and_out_of_order_bars():
    with pytest.raises(OHLCVValidationError, match="duplicados"):
        validate([bar(0), bar(0)])
    with pytest.raises(OHLCVValidationError, match="orden temporal"):
        validate([bar(1), bar(0)])


def test_rejects_gaps_by_default_and_records_them_when_allowed():
    with pytest.raises(OHLCVValidationError, match="hueco"):
        validate([bar(0), bar(2)])
    dataset = validate([bar(0), bar(2)], allow_gaps=True)
    assert dataset.manifest.gaps == (START + timedelta(minutes=1),)


def test_rejects_mixed_symbols_intervals_or_sources():
    with pytest.raises(OHLCVValidationError, match="símbolos"):
        validate([bar(0), bar(1, symbol="ETHUSDT")])
    with pytest.raises(OHLCVValidationError, match="fuentes"):
        validate([bar(0), bar(1, source="other")])
    with pytest.raises(OHLCVValidationError, match="símbolos"):
        validate([bar(0), bar(1, interval="5m")])


def test_rejects_first_timestamp_not_aligned_to_utc_interval_boundary():
    shifted = START + timedelta(seconds=1)
    with pytest.raises(OHLCVValidationError, match="límite UTC"):
        validate([bar(0, open_time=shifted)])


def test_rejects_unaligned_timestamp_and_out_of_range_data():
    with pytest.raises(OHLCVValidationError, match="alineado"):
        validate([bar(0), bar(1, open_time=START + timedelta(minutes=1, seconds=1))])
    with pytest.raises(OHLCVValidationError, match="fuera del rango"):
        validate([bar(10)])


def test_rejects_bars_not_closed_at_capture_time():
    with pytest.raises(OHLCVValidationError, match="cierre sea igual o posterior"):
        validate_ohlcv_dataset(
            [bar(0)],
            requested_start=START,
            requested_end=START + timedelta(minutes=10),
            captured_at=START + timedelta(seconds=59, milliseconds=999),
        )


def test_rejects_bar_ingested_after_dataset_capture_time():
    with pytest.raises(OHLCVValidationError, match="ingested_at"):
        validate_ohlcv_dataset(
            [bar(0, ingested_at=CAPTURED + timedelta(microseconds=1))],
            requested_start=START,
            requested_end=START + timedelta(minutes=10),
            captured_at=CAPTURED,
        )


def test_rejects_empty_dataset():
    with pytest.raises(OHLCVValidationError, match="vacío"):
        validate([])
