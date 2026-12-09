"""Pure PAPER order lifecycle and reservation arithmetic.

This module deliberately has no database, Pydantic, network, or exchange
dependencies. It validates proposed transitions and derives reservation
remainder; it does not authorize execution or persist economic events.
"""
from __future__ import annotations

from decimal import Decimal, localcontext
from typing import Iterable


PAPER_ORDER_STATUSES = frozenset(
    {
        "AWAITING_PRICE",
        "OPEN",
        "PARTIALLY_FILLED",
        "FILLED",
        "CANCELLED",
        "EXPIRED",
        "REJECTED",
    }
)

_ALLOWED_TRANSITIONS = {
    "AWAITING_PRICE": frozenset({"OPEN", "REJECTED"}),
    "OPEN": frozenset({"PARTIALLY_FILLED", "FILLED", "CANCELLED", "EXPIRED"}),
    "PARTIALLY_FILLED": frozenset(
        {"PARTIALLY_FILLED", "FILLED", "CANCELLED", "EXPIRED"}
    ),
    "FILLED": frozenset(),
    "CANCELLED": frozenset(),
    "EXPIRED": frozenset(),
    "REJECTED": frozenset(),
}


def validate_paper_order_transition(current_status: str, next_status: str) -> None:
    """Raise ValueError unless the proposed lifecycle transition is allowed.

    PARTIALLY_FILLED -> PARTIALLY_FILLED represents another partial fill event,
    not a no-op update. Terminal states can never be reopened.
    """
    if current_status not in PAPER_ORDER_STATUSES:
        raise ValueError("Estado PAPER actual desconocido.")
    if next_status not in PAPER_ORDER_STATUSES:
        raise ValueError("Estado PAPER destino desconocido.")
    if next_status not in _ALLOWED_TRANSITIONS[current_status]:
        raise ValueError(
            f"Transición PAPER no permitida: {current_status} -> {next_status}."
        )


def _validate_nonnegative_amount(name: str, amount: Decimal) -> None:
    if (
        not isinstance(amount, Decimal)
        or not amount.is_finite()
        or amount < 0
    ):
        raise ValueError(f"{name} debe ser un Decimal finito no negativo.")


def calculate_reservation_remaining(
    reserved_amount: Decimal,
    consumed_amounts: Iterable[Decimal] = (),
    released_amounts: Iterable[Decimal] = (),
) -> Decimal:
    """Derive unconsumed/unreleased cash without mutating reservation history.

    The caller must supply append-only CONSUMED and RELEASED movement amounts.
    A positive original reservation is required; movements cannot over-resolve it.
    """
    if (
        not isinstance(reserved_amount, Decimal)
        or not reserved_amount.is_finite()
        or reserved_amount <= 0
    ):
        raise ValueError("reserved_amount debe ser un Decimal finito positivo.")

    consumed = tuple(consumed_amounts)
    released = tuple(released_amounts)
    for amount in consumed:
        _validate_nonnegative_amount("consumed_amount", amount)
    for amount in released:
        _validate_nonnegative_amount("released_amount", amount)

    # Numeric(24, 8) values can be summed without context rounding.
    with localcontext() as context:
        context.prec = 50
        resolved_amount = sum(consumed, Decimal("0")) + sum(
            released, Decimal("0")
        )
        if resolved_amount > reserved_amount:
            raise ValueError(
                "El consumo y la liberación acumulados superan la reserva original."
            )
        return reserved_amount - resolved_amount
