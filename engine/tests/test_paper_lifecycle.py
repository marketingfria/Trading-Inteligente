from decimal import Decimal

import pytest

from trading_engine.paper_lifecycle import (
    calculate_reservation_remaining,
    validate_paper_order_transition,
)


@pytest.mark.parametrize(
    ("current", "next_status"),
    [
        ("AWAITING_PRICE", "OPEN"),
        ("AWAITING_PRICE", "REJECTED"),
        ("OPEN", "PARTIALLY_FILLED"),
        ("OPEN", "FILLED"),
        ("OPEN", "CANCELLED"),
        ("OPEN", "EXPIRED"),
        ("PARTIALLY_FILLED", "PARTIALLY_FILLED"),
        ("PARTIALLY_FILLED", "FILLED"),
        ("PARTIALLY_FILLED", "CANCELLED"),
        ("PARTIALLY_FILLED", "EXPIRED"),
    ],
)
def test_paper_order_lifecycle_accepts_allowed_transitions(current, next_status):
    validate_paper_order_transition(current, next_status)


@pytest.mark.parametrize(
    ("current", "next_status"),
    [
        ("AWAITING_PRICE", "PARTIALLY_FILLED"),
        ("AWAITING_PRICE", "CANCELLED"),
        ("OPEN", "OPEN"),
        ("PARTIALLY_FILLED", "OPEN"),
        ("FILLED", "OPEN"),
        ("FILLED", "CANCELLED"),
        ("CANCELLED", "OPEN"),
        ("EXPIRED", "OPEN"),
        ("REJECTED", "OPEN"),
        ("UNKNOWN", "OPEN"),
        ("OPEN", "UNKNOWN"),
    ],
)
def test_paper_order_lifecycle_rejects_invalid_transitions(current, next_status):
    with pytest.raises(ValueError):
        validate_paper_order_transition(current, next_status)


def test_reservation_remaining_subtracts_consumed_and_released_movements():
    remaining = calculate_reservation_remaining(
        Decimal("100"),
        consumed_amounts=(Decimal("25.50"), Decimal("14.50")),
        released_amounts=(Decimal("10"),),
    )
    assert remaining == Decimal("50.00")


def test_reservation_remaining_supports_zero_movements_without_mutation():
    consumed = [Decimal("12.25")]
    released = [Decimal("2.75")]
    remaining = calculate_reservation_remaining(
        Decimal("20"), consumed, released
    )
    assert remaining == Decimal("5.00")
    assert consumed == [Decimal("12.25")]
    assert released == [Decimal("2.75")]


@pytest.mark.parametrize(
    ("reserved", "consumed", "released"),
    [
        (Decimal("0"), (), ()),
        (Decimal("-1"), (), ()),
        (Decimal("NaN"), (), ()),
        (Decimal("10"), (Decimal("-1"),), ()),
        (Decimal("10"), (Decimal("Infinity"),), ()),
        (Decimal("10"), (), (Decimal("-1"),)),
        (Decimal("10"), (Decimal("7"),), (Decimal("4"),)),
        (Decimal("1.000000001"), (), ()),
        (Decimal("10000000000000000"), (), ()),
        (Decimal("10"), (Decimal("0.000000001"),), ()),
        (Decimal("10"), (), (Decimal("10000000000000000"),)),
    ],
)
def test_reservation_remaining_rejects_invalid_or_excess_movements(
    reserved, consumed, released
):
    with pytest.raises(ValueError):
        calculate_reservation_remaining(reserved, consumed, released)


@pytest.mark.parametrize(
    ("requested", "fills", "expected"),
    [
        (Decimal("1.00000000"), (), Decimal("0")),
        (Decimal("1.00000000"), (Decimal("0.25000000"), Decimal("0.75000000")), Decimal("1.00000000")),
        (Decimal("1.00000000"), (Decimal("0.125"), Decimal("0.125")), Decimal("0.250")),
    ],
)
def test_calculate_filled_quantity_sums_exact_decimal_amounts(requested, fills, expected):
    from trading_engine.paper_lifecycle import calculate_filled_quantity

    assert calculate_filled_quantity(requested, fills) == expected


@pytest.mark.parametrize(
    ("requested", "fills"),
    [
        (Decimal("1"), (Decimal("1.00000001"),)),
        (Decimal("1"), (Decimal("0"),)),
        (Decimal("1"), (Decimal("-0.1"),)),
        (Decimal("1"), (Decimal("NaN"),)),
        (Decimal("1"), (Decimal("Infinity"),)),
        (Decimal("1"), (Decimal("0.000000001"),)),
        (Decimal("0"), ()),
    ],
)
def test_calculate_filled_quantity_rejects_invalid_or_excess_quantities(requested, fills):
    from trading_engine.paper_lifecycle import calculate_filled_quantity

    with pytest.raises(ValueError):
        calculate_filled_quantity(requested, fills)


@pytest.mark.parametrize(
    ("status", "fills", "expected"),
    [
        ("OPEN", (), Decimal("0")),
        ("PARTIALLY_FILLED", (Decimal("0.4"),), Decimal("0.4")),
        ("FILLED", (Decimal("0.4"), Decimal("0.6")), Decimal("1.0")),
        ("CANCELLED", (Decimal("0.4"),), Decimal("0.4")),
        ("EXPIRED", (), Decimal("0")),
        ("AWAITING_PRICE", (), Decimal("0")),
        ("REJECTED", (), Decimal("0")),
    ],
)
def test_validate_paper_fill_progress_accepts_consistent_status(status, fills, expected):
    from trading_engine.paper_lifecycle import validate_paper_fill_progress

    assert validate_paper_fill_progress(Decimal("1"), fills, status) == expected


@pytest.mark.parametrize(
    ("status", "fills"),
    [
        ("OPEN", (Decimal("0.1"),)),
        ("PARTIALLY_FILLED", ()),
        ("PARTIALLY_FILLED", (Decimal("1"),)),
        ("FILLED", (Decimal("0.9"),)),
        ("CANCELLED", (Decimal("1"),)),
        ("EXPIRED", (Decimal("1"),)),
        ("AWAITING_PRICE", (Decimal("0.1"),)),
        ("REJECTED", (Decimal("0.1"),)),
        ("UNKNOWN", ()),
    ],
)
def test_validate_paper_fill_progress_rejects_inconsistent_status(status, fills):
    from trading_engine.paper_lifecycle import validate_paper_fill_progress

    with pytest.raises(ValueError):
        validate_paper_fill_progress(Decimal("1"), fills, status)
