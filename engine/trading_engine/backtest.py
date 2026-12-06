"""Núcleo determinista de backtesting, aislado de servicios de producción.

La señal se conoce al cierre de una barra y se ejecuta, como pronto, en la
apertura de la barra inmediatamente siguiente. No hay red, reloj ni base de datos.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import Decimal
from enum import StrEnum
import hashlib
import json

from .ohlcv import OHLCVBar, OHLCVValidationError, ValidatedDataset


_BPS = Decimal("10000")
_ZERO = Decimal("0")


class BacktestError(ValueError):
    """Entrada o transición inválida en la simulación."""


class SignalAction(StrEnum):
    ENTER_LONG = "ENTER_LONG"
    EXIT_LONG = "EXIT_LONG"


class FillSide(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


@dataclass(frozen=True, slots=True)
class CostModel:
    fee_bps_per_side: Decimal
    spread_bps: Decimal
    slippage_bps: Decimal

    def __post_init__(self) -> None:
        for name in ("fee_bps_per_side", "spread_bps", "slippage_bps"):
            value = getattr(self, name)
            if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
                raise BacktestError(f"{name} debe ser Decimal finito no negativo.")


@dataclass(frozen=True, slots=True)
class MarketSignal:
    action: SignalAction
    generated_at: object
    quantity: Decimal | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.action, SignalAction):
            raise BacktestError("action no válida.")
        if self.generated_at is None:
            raise BacktestError("generated_at es obligatorio.")
        if self.action is SignalAction.ENTER_LONG:
            if not isinstance(self.quantity, Decimal) or not self.quantity.is_finite() or self.quantity <= 0:
                raise BacktestError("ENTER_LONG requiere quantity Decimal positiva.")
        elif self.quantity is not None:
            raise BacktestError("EXIT_LONG cierra la posición completa; quantity debe ser None.")


@dataclass(frozen=True, slots=True)
class Fill:
    fill_id: str
    symbol: str
    side: FillSide
    signal_time: object
    execution_time: object
    quantity: Decimal
    reference_price: Decimal
    price: Decimal
    notional: Decimal
    fee: Decimal
    spread_bps: Decimal
    slippage_bps: Decimal


@dataclass(frozen=True, slots=True)
class SimulationLedger:
    cash: Decimal
    quantity: Decimal = _ZERO
    average_entry_cost: Decimal = _ZERO
    fees_paid: Decimal = _ZERO
    realized_pnl: Decimal = _ZERO

    def __post_init__(self) -> None:
        for name in ("cash", "quantity", "average_entry_cost", "fees_paid", "realized_pnl"):
            value = getattr(self, name)
            if not isinstance(value, Decimal) or not value.is_finite():
                raise BacktestError(f"{name} debe ser Decimal finito.")
        if self.cash < 0 or self.quantity < 0 or self.fees_paid < 0:
            raise BacktestError("Cash, quantity y fees_paid no pueden ser negativos.")
        if self.quantity == 0 and self.average_entry_cost != 0:
            raise BacktestError("Una posición vacía no puede conservar coste de entrada.")
        if self.quantity > 0 and self.average_entry_cost <= 0:
            raise BacktestError("Una posición abierta requiere coste de entrada positivo.")

    def apply(self, fill: Fill) -> "SimulationLedger":
        if fill.quantity <= 0 or fill.price <= 0 or fill.fee < 0:
            raise BacktestError("Fill con cantidad/precio/comisión inválidos.")
        if fill.notional != fill.quantity * fill.price:
            raise BacktestError("El nominal del fill no coincide con cantidad por precio.")
        if fill.side is FillSide.BUY:
            if self.quantity != 0:
                raise BacktestError("La primera versión solo permite una posición LONG.")
            debit = fill.notional + fill.fee
            if debit > self.cash:
                raise BacktestError("Efectivo insuficiente para el fill.")
            return replace(
                self,
                cash=self.cash - debit,
                quantity=fill.quantity,
                average_entry_cost=(debit / fill.quantity),
                fees_paid=self.fees_paid + fill.fee,
            )

        if fill.side is not FillSide.SELL or self.quantity == 0:
            raise BacktestError("No se puede vender sin una posición LONG.")
        if fill.quantity != self.quantity:
            raise BacktestError("La primera versión solo permite cerrar la posición completa.")
        proceeds = fill.notional - fill.fee
        if proceeds < 0:
            raise BacktestError("La comisión supera los ingresos del fill.")
        net_pnl = proceeds - (self.average_entry_cost * fill.quantity)
        return replace(
            self,
            cash=self.cash + proceeds,
            quantity=_ZERO,
            average_entry_cost=_ZERO,
            fees_paid=self.fees_paid + fill.fee,
            realized_pnl=self.realized_pnl + net_pnl,
        )

    def equity(self, mark_price: Decimal) -> Decimal:
        if not isinstance(mark_price, Decimal) or not mark_price.is_finite() or mark_price <= 0:
            raise BacktestError("mark_price debe ser Decimal positivo y finito.")
        return self.cash + self.quantity * mark_price


def _interval_delta(interval: str) -> timedelta:
    units = {"m": 60, "h": 3600, "d": 86400}
    try:
        amount = int(interval[:-1])
        seconds = amount * units[interval[-1]]
    except (ValueError, KeyError, IndexError):
        raise BacktestError("Intervalo no soportado por el iterador causal.") from None
    if amount <= 0:
        raise BacktestError("Intervalo inválido.")
    return timedelta(seconds=seconds)


def iter_causal_pairs(dataset: ValidatedDataset):
    """Produce pares (barra de señal, siguiente barra de ejecución)."""
    if not isinstance(dataset, ValidatedDataset):
        raise BacktestError("Se requiere un ValidatedDataset.")
    delta = _interval_delta(dataset.manifest.interval)
    for index in range(len(dataset.bars) - 1):
        signal_bar = dataset.bars[index]
        execution_bar = dataset.bars[index + 1]
        if execution_bar.open_time != signal_bar.open_time + delta:
            raise BacktestError("No se ejecuta a través de huecos de datos.")
        if execution_bar.open_time <= signal_bar.close_time:
            raise BacktestError("La apertura de ejecución no es posterior al cierre de señal.")
        yield signal_bar, execution_bar


def execute_signal_at_next_open(
    signal: MarketSignal,
    signal_bar: OHLCVBar,
    execution_bar: OHLCVBar,
    costs: CostModel,
    ledger: SimulationLedger,
) -> tuple[Fill, SimulationLedger]:
    """Genera un fill conservador al open siguiente y aplica el ledger aislado."""
    if signal.generated_at != signal_bar.close_time:
        raise BacktestError("La señal debe estar fechada al cierre de su barra.")
    if execution_bar.symbol != signal_bar.symbol or execution_bar.interval != signal_bar.interval:
        raise BacktestError("Las barras de señal y ejecución no coinciden.")
    if execution_bar.open_time <= signal_bar.close_time:
        raise BacktestError("Look-ahead: la ejecución debe ser posterior a la señal.")
    if execution_bar.open_time != signal_bar.open_time + _interval_delta(signal_bar.interval):
        raise BacktestError("No se permite ejecutar después de un hueco.")
    if not execution_bar.is_closed:
        raise BacktestError("La barra de ejecución debe estar cerrada en el dataset validado.")

    if signal.action is SignalAction.ENTER_LONG:
        side = FillSide.BUY
        quantity = signal.quantity
        assert quantity is not None
        if ledger.quantity != 0:
            raise BacktestError("Ya existe una posición LONG.")
    else:
        side = FillSide.SELL
        if ledger.quantity <= 0:
            raise BacktestError("EXIT_LONG sin posición abierta.")
        quantity = ledger.quantity

    adverse_bps = costs.spread_bps / Decimal("2") + costs.slippage_bps
    factor = Decimal("1") + adverse_bps / _BPS if side is FillSide.BUY else Decimal("1") - adverse_bps / _BPS
    if factor <= 0:
        raise BacktestError("Spread/slippage producen un precio no positivo.")
    price = execution_bar.open * factor
    notional = quantity * price
    fee = notional * costs.fee_bps_per_side / _BPS

    identity = {
        "symbol": signal_bar.symbol,
        "interval": signal_bar.interval,
        "signal_time": signal_bar.close_time.isoformat(),
        "execution_time": execution_bar.open_time.isoformat(),
        "side": side.value,
        "quantity": str(quantity),
        "reference_price": str(execution_bar.open),
        "price": str(price),
        "fee": str(fee),
        "spread_bps": str(costs.spread_bps),
        "slippage_bps": str(costs.slippage_bps),
    }
    fill_id = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    fill = Fill(
        fill_id=fill_id,
        symbol=signal_bar.symbol,
        side=side,
        signal_time=signal_bar.close_time,
        execution_time=execution_bar.open_time,
        quantity=quantity,
        reference_price=execution_bar.open,
        price=price,
        notional=notional,
        fee=fee,
        spread_bps=costs.spread_bps,
        slippage_bps=costs.slippage_bps,
    )
    return fill, ledger.apply(fill)
