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


_MAX_NUMERIC_24_8 = Decimal("9999999999999999.99999999")


def _validate_numeric_24_8(name: str, amount: Decimal, *, allow_zero: bool) -> None:
    if (
        not isinstance(amount, Decimal)
        or not amount.is_finite()
        or (amount < 0 if allow_zero else amount <= 0)
        or amount > _MAX_NUMERIC_24_8
        or max(0, -amount.as_tuple().exponent) > 8
    ):
        qualifier = "no negativo" if allow_zero else "positivo"
        raise ValueError(
            f"{name} debe ser un Decimal finito {qualifier} compatible con Numeric(24, 8)."
        )


def calculate_reservation_remaining(
    reserved_amount: Decimal,
    consumed_amounts: Iterable[Decimal] = (),
    released_amounts: Iterable[Decimal] = (),
) -> Decimal:
    """Derive unconsumed/unreleased cash without mutating reservation history.

    The caller must supply append-only CONSUMED and RELEASED movement amounts.
    A positive original reservation is required; movements cannot over-resolve it.
    """
    _validate_numeric_24_8("reserved_amount", reserved_amount, allow_zero=False)

    consumed = tuple(consumed_amounts)
    released = tuple(released_amounts)
    for amount in consumed:
        _validate_numeric_24_8("consumed_amount", amount, allow_zero=True)
    for amount in released:
        _validate_numeric_24_8("released_amount", amount, allow_zero=True)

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



def calculate_filled_quantity(
    requested_quantity: Decimal,
    fill_quantities: Iterable[Decimal] = (),
) -> Decimal:
    """Sum immutable fill quantities exactly and reject any overfill.

    Quantities follow the domain's Numeric(24, 8) precision. No rounding or
    exchange step-size inference is performed here; the market-rule validator
    must validate lot size before a fill is accepted.
    """
    if (
        not isinstance(requested_quantity, Decimal)
        or not requested_quantity.is_finite()
        or requested_quantity <= 0
        or requested_quantity > Decimal("9999999999999999.99999999")
        or max(0, -requested_quantity.as_tuple().exponent) > 8
    ):
        raise ValueError("requested_quantity debe ser un Decimal finito positivo con máximo 8 decimales.")

    quantities = tuple(fill_quantities)
    for quantity in quantities:
        if (
            not isinstance(quantity, Decimal)
            or not quantity.is_finite()
            or quantity <= 0
            or quantity > Decimal("9999999999999999.99999999")
            or max(0, -quantity.as_tuple().exponent) > 8
        ):
            raise ValueError("Cada fill debe tener una cantidad Decimal finita positiva con máximo 8 decimales.")

    with localcontext() as context:
        context.prec = 50
        filled_quantity = sum(quantities, Decimal("0"))
        if filled_quantity > requested_quantity:
            raise ValueError("La cantidad acumulada de fills supera la cantidad solicitada.")
        return filled_quantity


def validate_paper_fill_progress(
    requested_quantity: Decimal,
    fill_quantities: Iterable[Decimal],
    order_status: str,
) -> Decimal:
    """Validate status against exact cumulative fills; return filled quantity.

    CANCELLED/EXPIRED may retain partial fills, but never a fully filled order.
    The function is a pure consistency check, not a state transition or fill
    authorization mechanism.
    """
    filled_quantity = calculate_filled_quantity(requested_quantity, fill_quantities)
    if order_status not in PAPER_ORDER_STATUSES:
        raise ValueError("Estado PAPER desconocido para validar fills.")

    if order_status == "OPEN" and filled_quantity != 0:
        raise ValueError("Una orden OPEN no puede tener fills contabilizados.")
    if order_status == "PARTIALLY_FILLED" and not (
        Decimal("0") < filled_quantity < requested_quantity
    ):
        raise ValueError("PARTIALLY_FILLED requiere una cantidad acumulada mayor que cero e inferior a la solicitada.")
    if order_status == "FILLED" and filled_quantity != requested_quantity:
        raise ValueError("FILLED requiere que la cantidad acumulada coincida exactamente con la solicitada.")
    if order_status in {"CANCELLED", "EXPIRED"} and filled_quantity >= requested_quantity:
        raise ValueError("Una orden CANCELLED/EXPIRED debe conservar un remanente no ejecutado.")
    if order_status in {"AWAITING_PRICE", "REJECTED"} and filled_quantity != 0:
        raise ValueError("Una orden AWAITING_PRICE/REJECTED no puede contener fills.")
    return filled_quantity
