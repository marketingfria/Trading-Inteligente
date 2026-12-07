"""Curva de equity y manifiesto reproducible para resultados offline."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
import hashlib
import json

from .backtest import BacktestError, CostModel, Fill, FillSide, SimulationLedger
from .ohlcv import ValidatedDataset


@dataclass(frozen=True, slots=True)
class EquityPoint:
    timestamp: datetime
    cash: Decimal
    position_quantity: Decimal
    mark_price: Decimal
    equity: Decimal
    unrealized_pnl: Decimal
    realized_pnl: Decimal
    fees_paid: Decimal


@dataclass(frozen=True, slots=True)
class BacktestManifest:
    dataset_sha256: str
    starting_cash: Decimal
    fee_bps_per_side: Decimal
    spread_bps: Decimal
    slippage_bps: Decimal
    fill_ids: tuple[str, ...]
    result_sha256: str


@dataclass(frozen=True, slots=True)
class BacktestResult:
    equity_curve: tuple[EquityPoint, ...]
    fills: tuple[Fill, ...]
    final_ledger: SimulationLedger
    final_equity: Decimal
    total_return: Decimal
    max_drawdown: Decimal
    manifest: BacktestManifest


def _decimal_text(value: Decimal) -> str:
    return str(value)


def _interval_delta(interval: str) -> timedelta:
    units = {"m": 60, "h": 3600, "d": 86400}
    try:
        amount = int(interval[:-1])
        seconds = amount * units[interval[-1]]
    except (ValueError, KeyError, IndexError):
        raise BacktestError("Intervalo no soportado al auditar fills.") from None
    if amount <= 0:
        raise BacktestError("Intervalo inválido al auditar fills.")
    return timedelta(seconds=seconds)


def build_backtest_result(
    dataset: ValidatedDataset,
    fills: tuple[Fill, ...] | list[Fill],
    *,
    starting_cash: Decimal,
    costs: CostModel,
) -> BacktestResult:
    """Reconstruye ledger y equity marcando cada barra al cierre, sin datos futuros."""
    if not isinstance(dataset, ValidatedDataset):
        raise BacktestError("Se requiere un ValidatedDataset.")
    if not isinstance(starting_cash, Decimal) or not starting_cash.is_finite() or starting_cash <= 0:
        raise BacktestError("starting_cash debe ser Decimal positivo y finito.")
    if not isinstance(costs, CostModel):
        raise BacktestError("Se requiere un CostModel.")

    ordered_fills = tuple(fills)
    if any(not isinstance(fill, Fill) for fill in ordered_fills):
        raise BacktestError("Todos los fills deben ser Fill.")
    if len({fill.fill_id for fill in ordered_fills}) != len(ordered_fills):
        raise BacktestError("Hay fill_id duplicados.")
    if tuple(sorted(ordered_fills, key=lambda item: item.execution_time)) != ordered_fills:
        raise BacktestError("Los fills deben estar ordenados cronológicamente.")

    bars_by_open = {bar.open_time: (index, bar) for index, bar in enumerate(dataset.bars)}
    fills_by_open: dict[object, list[Fill]] = {}
    for fill in ordered_fills:
        if fill.symbol != dataset.manifest.symbol:
            raise BacktestError("El fill pertenece a otro símbolo.")
        if fill.execution_time not in bars_by_open:
            raise BacktestError("El fill no coincide con la apertura de una barra del dataset.")
        bar_index, bar = bars_by_open[fill.execution_time]
        if bar_index == 0:
            raise BacktestError("No existe una barra previa que justifique la señal.")
        signal_bar = dataset.bars[bar_index - 1]
        if fill.signal_time != signal_bar.close_time or fill.execution_time <= fill.signal_time:
            raise BacktestError("La señal debe corresponder al cierre de la barra inmediatamente anterior.")
        if bar.open_time != signal_bar.open_time + _interval_delta(signal_bar.interval):
            raise BacktestError("No se admite un fill después de un hueco de datos.")
        if fill.reference_price != bar.open:
            raise BacktestError("El precio de referencia del fill no coincide con el open.")
        if fill.side not in (FillSide.BUY, FillSide.SELL):
            raise BacktestError("Lado de fill no válido.")
        if fill.quantity <= 0 or fill.price <= 0 or fill.notional != fill.quantity * fill.price:
            raise BacktestError("Cantidad, precio o nominal del fill inválidos.")
        if fill.spread_bps != costs.spread_bps or fill.slippage_bps != costs.slippage_bps:
            raise BacktestError("Los costes del fill no coinciden con el modelo declarado.")
        adverse_bps = costs.spread_bps / Decimal("2") + costs.slippage_bps
        direction = Decimal("1") if fill.side is FillSide.BUY else Decimal("-1")
        expected_price = bar.open * (Decimal("1") + direction * adverse_bps / Decimal("10000"))
        if fill.price != expected_price:
            raise BacktestError("El precio del fill no coincide con spread y slippage declarados.")
        if fill.fee != fill.notional * costs.fee_bps_per_side / Decimal("10000"):
            raise BacktestError("La comisión del fill no coincide con el modelo declarado.")
        fills_by_open.setdefault(fill.execution_time, []).append(fill)

    ledger = SimulationLedger(starting_cash)
    points: list[EquityPoint] = []
    for bar in dataset.bars:
        for fill in fills_by_open.get(bar.open_time, []):
            ledger = ledger.apply(fill)
        equity = ledger.equity(bar.close)
        unrealized = equity - ledger.cash - ledger.average_entry_cost * ledger.quantity
        points.append(EquityPoint(
            timestamp=bar.close_time,
            cash=ledger.cash,
            position_quantity=ledger.quantity,
            mark_price=bar.close,
            equity=equity,
            unrealized_pnl=unrealized,
            realized_pnl=ledger.realized_pnl,
            fees_paid=ledger.fees_paid,
        ))

    final_equity = points[-1].equity
    peak = starting_cash
    max_drawdown = Decimal("0")
    for point in points:
        peak = max(peak, point.equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - point.equity) / peak)
    total_return = (final_equity - starting_cash) / starting_cash

    identity = {
        "dataset_sha256": dataset.manifest.content_sha256,
        "starting_cash": _decimal_text(starting_cash),
        "costs": {
            "fee_bps_per_side": _decimal_text(costs.fee_bps_per_side),
            "spread_bps": _decimal_text(costs.spread_bps),
            "slippage_bps": _decimal_text(costs.slippage_bps),
        },
        "fills": [
            {
                "fill_id": fill.fill_id,
                "execution_time": fill.execution_time.isoformat(),
                "side": fill.side.value,
                "quantity": _decimal_text(fill.quantity),
                "price": _decimal_text(fill.price),
                "fee": _decimal_text(fill.fee),
            }
            for fill in ordered_fills
        ],
        "equity": [
            {
                "timestamp": point.timestamp.isoformat(),
                "cash": _decimal_text(point.cash),
                "quantity": _decimal_text(point.position_quantity),
                "mark": _decimal_text(point.mark_price),
                "equity": _decimal_text(point.equity),
                "realized": _decimal_text(point.realized_pnl),
                "unrealized": _decimal_text(point.unrealized_pnl),
                "fees": _decimal_text(point.fees_paid),
            }
            for point in points
        ],
    }
    digest = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    manifest = BacktestManifest(
        dataset_sha256=dataset.manifest.content_sha256,
        starting_cash=starting_cash,
        fee_bps_per_side=costs.fee_bps_per_side,
        spread_bps=costs.spread_bps,
        slippage_bps=costs.slippage_bps,
        fill_ids=tuple(fill.fill_id for fill in ordered_fills),
        result_sha256=digest,
    )
    return BacktestResult(
        equity_curve=tuple(points),
        fills=ordered_fills,
        final_ledger=ledger,
        final_equity=final_equity,
        total_return=total_return,
        max_drawdown=max_drawdown,
        manifest=manifest,
    )
