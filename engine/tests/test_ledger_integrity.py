from decimal import Decimal

import pytest

from trading_engine.ledger_integrity import canonical_decimal, validate_ledger_rows


def _row(entry_type, amount, created_at):
    return {
        "entry_type": entry_type,
        "amount": amount,
        "currency": "USDT",
        "created_at": created_at,
    }


def test_canonical_decimal_preserves_exact_text_contract():
    assert canonical_decimal(Decimal("1000.00000000")) == "1000"
    assert canonical_decimal("1.23000000") == "1.23"
    with pytest.raises(ValueError):
        canonical_decimal("1E+3")


def test_validator_rejects_negative_intermediate_balance_not_only_final_balance():
    rows = (
        _row("INITIAL_DEPOSIT", "100", "2026-12-13 10:00:00"),
        _row("WITHDRAWAL", "-150", "2026-12-13 10:00:01"),
        _row("DEPOSIT", "100", "2026-12-13 10:00:02"),
    )
    result = validate_ledger_rows(rows)
    assert result.economic_status == "UNRELIABLE"
    assert result.economic_issue == "NEGATIVE_INTERMEDIATE_BALANCE"
    assert result.balance is None


def test_validator_accepts_legacy_utc_and_iso_timestamps_with_equal_instants():
    rows = (
        _row("INITIAL_DEPOSIT", "100", "2026-12-13 10:00:00"),
        _row("DEPOSIT", "5", "2026-12-13T10:00:00Z"),
    )
    result = validate_ledger_rows(rows)
    assert result.economic_status == "VALID"
    assert result.temporal_status == "VALID"
    assert result.balance == Decimal("105")


@pytest.mark.parametrize(
    ("timestamps", "issue"),
    [
        ((None,), "TIMESTAMP_INVALID"),
        (("not-a-date",), "TIMESTAMP_INVALID"),
        (("2026-12-13T10:00:01Z", "2026-12-13T10:00:00Z"), "TIMESTAMP_REGRESSION"),
    ],
)
def test_validator_marks_invalid_or_regressive_timestamps_without_invalidating_balance(timestamps, issue):
    rows = tuple(
        _row("INITIAL_DEPOSIT" if index == 0 else "DEPOSIT", "100" if index == 0 else "5", stamp)
        for index, stamp in enumerate(timestamps)
    )
    result = validate_ledger_rows(rows)
    assert result.economic_status == "VALID"
    assert result.temporal_status == "UNRELIABLE"
    assert result.temporal_issue == issue
    assert result.balance == Decimal("100" if len(rows) == 1 else "105")
