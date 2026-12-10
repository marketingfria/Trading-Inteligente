"""Platform-neutral request contracts for the trading domain.

This module deliberately uses only the Python standard library. It is the
first extraction step toward sharing domain rules between the backend and
Android; HTTP/Pydantic adapters remain outside this package.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
import re
from typing import Literal

Side = Literal["LONG", "SHORT"]
TradeAction = Literal["BUY", "SELL"]
OrderType = Literal["MARKET", "LIMIT"]
_SYMBOL = re.compile(r"^[A-Z0-9._-]{2,32}$")
_MAX_MONEY = Decimal("1000000000")
_MAX_DECIMAL = Decimal("9999999999999999.99999999")


def _positive_decimal(name: str, value: Decimal) -> None:
    if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
        raise ValueError(f"{name} debe ser un Decimal finito mayor que cero.")
    if value > _MAX_DECIMAL or max(0, -value.as_tuple().exponent) > 8:
        raise ValueError(f"{name} excede la precisión admitida.")


def _validate_symbol(symbol: str) -> None:
    if not isinstance(symbol, str) or _SYMBOL.fullmatch(symbol) is None:
        raise ValueError("symbol debe contener entre 2 y 32 caracteres A-Z, 0-9, punto, guion o guion bajo.")


def _validate_idempotency_key(key: str) -> None:
    # Match the existing API schema: length only, with no character pattern.
    if not isinstance(key, str) or not 8 <= len(key) <= 128:
        raise ValueError("idempotency_key debe tener entre 8 y 128 caracteres.")


@dataclass(frozen=True, slots=True)
class CreatePaperOrder:
    """Validated PAPER intent; creation never implies risk approval or a fill."""

    symbol: str
    side: Side
    trade_action: TradeAction
    order_type: OrderType
    quantity: Decimal
    stop_price: Decimal
    idempotency_key: str
    limit_price: Decimal | None = None

    def __post_init__(self) -> None:
        _validate_symbol(self.symbol)
        if self.side not in ("LONG", "SHORT"):
            raise ValueError("side debe ser LONG o SHORT.")
        if self.trade_action not in ("BUY", "SELL"):
            raise ValueError("trade_action debe ser BUY o SELL.")
        if self.order_type not in ("MARKET", "LIMIT"):
            raise ValueError("order_type debe ser MARKET o LIMIT.")
        _positive_decimal("quantity", self.quantity)
        _positive_decimal("stop_price", self.stop_price)
        _validate_idempotency_key(self.idempotency_key)
        if self.order_type == "LIMIT" and self.limit_price is None:
            raise ValueError("Una orden LIMIT requiere limit_price.")
        if self.order_type == "MARKET" and self.limit_price is not None:
            raise ValueError("Una orden MARKET no admite limit_price.")
        if self.limit_price is not None:
            _positive_decimal("limit_price", self.limit_price)
            if self.side == "LONG" and self.stop_price >= self.limit_price:
                raise ValueError("En LONG, stop_price debe ser inferior a limit_price.")
            if self.side == "SHORT" and self.stop_price <= self.limit_price:
                raise ValueError("En SHORT, stop_price debe ser superior a limit_price.")


@dataclass(frozen=True, slots=True)
class RiskCheck:
    """Informational risk inputs; this contract cannot authorize execution."""

    side: Side
    entry_price: Decimal
    stop_price: Decimal
    round_trip_fee_bps: Decimal = Decimal("0")
    round_trip_spread_bps: Decimal = Decimal("0")
    round_trip_slippage_bps: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        if self.side not in ("LONG", "SHORT"):
            raise ValueError("side debe ser LONG o SHORT.")
        _positive_decimal("entry_price", self.entry_price)
        _positive_decimal("stop_price", self.stop_price)
        if self.side == "LONG" and self.stop_price >= self.entry_price:
            raise ValueError("Para LONG, el stop debe estar por debajo de la entrada.")
        if self.side == "SHORT" and self.stop_price <= self.entry_price:
            raise ValueError("Para SHORT, el stop debe estar por encima de la entrada.")
        for name, value in (
            ("round_trip_fee_bps", self.round_trip_fee_bps),
            ("round_trip_spread_bps", self.round_trip_spread_bps),
            ("round_trip_slippage_bps", self.round_trip_slippage_bps),
        ):
            if (
                not isinstance(value, Decimal)
                or not value.is_finite()
                or value < 0
                or value > 1000
                or max(0, -value.as_tuple().exponent) > 4
                or len(value.as_tuple().digits) > 8
            ):
                raise ValueError(f"{name} debe estar entre 0 y 1000 puntos básicos, con máximo 4 decimales.")


@dataclass(frozen=True, slots=True)
class OpenPaperPosition:
    """Validated LONG/SHORT position request; execution policy stays in the service."""

    symbol: str
    side: Side
    quantity: Decimal
    entry_price: Decimal
    stop_price: Decimal
    idempotency_key: str
    round_trip_fee_bps: Decimal = Decimal("0")
    round_trip_spread_bps: Decimal = Decimal("0")
    round_trip_slippage_bps: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        _validate_symbol(self.symbol)
        if self.side not in ("LONG", "SHORT"):
            raise ValueError("side debe ser LONG o SHORT.")
        _positive_decimal("quantity", self.quantity)
        _validate_idempotency_key(self.idempotency_key)
        RiskCheck(
            side=self.side, entry_price=self.entry_price, stop_price=self.stop_price,
            round_trip_fee_bps=self.round_trip_fee_bps,
            round_trip_spread_bps=self.round_trip_spread_bps,
            round_trip_slippage_bps=self.round_trip_slippage_bps,
        )


@dataclass(frozen=True, slots=True)
class ClosePaperPosition:
    """Validated command to close a PAPER position."""

    idempotency_key: str

    def __post_init__(self) -> None:
        _validate_idempotency_key(self.idempotency_key)


@dataclass(frozen=True, slots=True)
class LedgerMovement:
    """Validated virtual-ledger deposit or withdrawal command."""

    amount: Decimal
    idempotency_key: str
    description: str = "Movimiento de cartera virtual"

    def __post_init__(self) -> None:
        _positive_decimal("amount", self.amount)
        if self.amount > _MAX_MONEY:
            raise ValueError("amount supera el máximo permitido.")
        if max(0, -self.amount.as_tuple().exponent) > 8:
            raise ValueError("amount admite como máximo 8 decimales.")
        _validate_idempotency_key(self.idempotency_key)
        if re.fullmatch(r"[A-Za-z0-9._:-]{8,128}", self.idempotency_key) is None:
            raise ValueError("idempotency_key contiene caracteres no admitidos.")
        if not isinstance(self.description, str) or not 1 <= len(self.description) <= 240:
            raise ValueError("description debe contener entre 1 y 240 caracteres.")


@dataclass(frozen=True, slots=True)
class CancelPaperOrder:
    """Validated request to cancel a pending PAPER order."""

    idempotency_key: str

    def __post_init__(self) -> None:
        _validate_idempotency_key(self.idempotency_key)


@dataclass(frozen=True, slots=True)
class CreateVirtualPortfolio:
    """Initial virtual portfolio configuration; no real funds are represented."""

    initial_balance: Decimal = Decimal("1000.00")
    currency: Literal["USDT"] = "USDT"

    def __post_init__(self) -> None:
        if (
            not isinstance(self.initial_balance, Decimal)
            or not self.initial_balance.is_finite()
            or self.initial_balance <= 0
        ):
            raise ValueError("initial_balance debe ser un Decimal finito mayor que cero.")
        if self.initial_balance > _MAX_MONEY:
            raise ValueError("initial_balance supera el máximo permitido.")
        if max(0, -self.initial_balance.as_tuple().exponent) > 8:
            raise ValueError("initial_balance admite como máximo 8 decimales.")
        if self.currency != "USDT":
            raise ValueError("La cartera inicial solo admite USDT.")


@dataclass(frozen=True, slots=True)
class ApplyPaperFill:
    """Validated PAPER fill intent; service-side authorization is still mandatory."""

    order_id: str
    source_quote_id: str
    fill_sequence: int
    quantity: Decimal
    price: Decimal
    quote_quantity: Decimal
    fee_amount: Decimal
    fee_currency: Literal["USDT"]
    idempotency_key: str
    executed_at: datetime

    def __post_init__(self) -> None:
        from uuid import UUID

        for name, value in (
            ("order_id", self.order_id),
            ("source_quote_id", self.source_quote_id),
        ):
            if not isinstance(value, str) or len(value) != 36:
                raise ValueError(f"{name} debe ser un UUID válido.")
            try:
                UUID(value)
            except (ValueError, AttributeError, TypeError) as exc:
                raise ValueError(f"{name} debe ser un UUID válido.") from exc

        if (
            not isinstance(self.fill_sequence, int)
            or isinstance(self.fill_sequence, bool)
            or self.fill_sequence <= 0
        ):
            raise ValueError("fill_sequence debe ser un entero positivo.")

        _positive_decimal("quantity", self.quantity)
        _positive_decimal("price", self.price)
        _positive_decimal("quote_quantity", self.quote_quantity)

        if (
            not isinstance(self.fee_amount, Decimal)
            or not self.fee_amount.is_finite()
            or self.fee_amount < 0
            or self.fee_amount > _MAX_DECIMAL
            or max(0, -self.fee_amount.as_tuple().exponent) > 8
        ):
            raise ValueError("fee_amount debe ser un Decimal finito no negativo con máximo 8 decimales.")

        if self.fee_currency != "USDT":
            raise ValueError("La primera versión PAPER solo admite comisión en USDT.")

        expected_quote_quantity = self.quantity * self.price
        if self.quote_quantity != expected_quote_quantity:
            raise ValueError("quote_quantity debe coincidir exactamente con quantity × price.")

        _validate_idempotency_key(self.idempotency_key)
        if re.fullmatch(r"[A-Za-z0-9._:-]{8,128}", self.idempotency_key) is None:
            raise ValueError("idempotency_key contiene caracteres no admitidos.")

        if (
            not isinstance(self.executed_at, datetime)
            or self.executed_at.tzinfo is None
            or self.executed_at.utcoffset() is None
        ):
            raise ValueError("executed_at debe ser una fecha/hora con zona horaria válida.")
