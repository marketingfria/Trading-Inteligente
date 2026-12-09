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
    ],
)
def test_reservation_remaining_rejects_invalid_or_excess_movements(
    reserved, consumed, released
):
    with pytest.raises(ValueError):
        calculate_reservation_remaining(reserved, consumed, released)
