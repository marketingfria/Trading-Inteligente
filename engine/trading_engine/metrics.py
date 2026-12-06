"""Métricas de rendimiento con convenciones explícitas para backtests offline."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext

from .backtest import Fill, FillSide
from .results import BacktestResult


_ZERO = Decimal("0")
_ONE = Decimal("1")


class MetricsError(ValueError):
    """El resultado o los parámetros no permiten calcular métricas fiables."""


@dataclass(frozen=True, slots=True)
class PerformanceMetrics:
    """Ratios anualizados y estadísticas de operaciones cerradas.

    Sharpe: media aritmética de retornos simples excedentes / desviación
    estándar muestral; anualización sqrt(periods_per_year).
    Sortino: media de retornos excedentes / RMS de min(retorno - MAR, 0)
    sobre todos los periodos. Profit factor y payoff usan P&L neto por trade.
    """

    observation_count: int
    periods_per_year: int
    minimum_observations: int
    minimum_ratio_observations: int
    minimum_closed_trades: int
    minimum_ratio_trades: int
    risk_free_rate_per_period: Decimal
    minimum_acceptable_return_per_period: Decimal
    sharpe_ratio: Decimal | None
    sharpe_status: str
    sortino_ratio: Decimal | None
    sortino_status: str
    profit_factor: Decimal | None
    profit_factor_status: str
    win_rate: Decimal | None
    average_win: Decimal | None
    average_loss: Decimal | None
    payoff_ratio: Decimal | None
    closed_trades: int
    winning_trades: int
    losing_trades: int
    breakeven_trades: int
    max_drawdown: Decimal


def _finite_decimal(value: Decimal, name: str) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise MetricsError(f"{name} debe ser Decimal finito.")


def _closed_trade_pnls(fills: tuple[Fill, ...]) -> tuple[Decimal, ...]:
    pnls: list[Decimal] = []
    open_buy: Fill | None = None
    previous_time = None
    for fill in fills:
        if not isinstance(fill, Fill):
            raise MetricsError("El resultado contiene un fill inválido.")
        if previous_time is not None and fill.execution_time < previous_time:
            raise MetricsError("Los fills no están ordenados cronológicamente.")
        previous_time = fill.execution_time
        if fill.side is FillSide.BUY:
            if open_buy is not None:
                raise MetricsError("Se detectó más de una entrada LONG sin cierre.")
            open_buy = fill
        elif fill.side is FillSide.SELL:
            if open_buy is None:
                raise MetricsError("Se detectó una salida sin entrada LONG.")
            pnls.append((fill.notional - fill.fee) - (open_buy.notional + open_buy.fee))
            open_buy = None
        else:
            raise MetricsError("Lado de fill desconocido.")
    # Una posición abierta no es un trade cerrado y no entra en ratios de trades.
    return tuple(pnls)


def calculate_performance_metrics(
    result: BacktestResult,
    *,
    periods_per_year: int,
    risk_free_rate_per_period: Decimal = _ZERO,
    minimum_observations: int = 30,
    minimum_closed_trades: int = 1,
    minimum_ratio_observations: int = 2,
    minimum_ratio_trades: int = 1,
    minimum_acceptable_return_per_period: Decimal = _ZERO,
) -> PerformanceMetrics:
    """Calcula ratios sin inferir frecuencia ni umbrales de la muestra.

    La curva aporta un retorno por barra: primer cierre vs. capital inicial y,
    después, variación entre cierres consecutivos. El llamador declara la
    frecuencia anual y las tasas por periodo; no se infieren del intervalo.
    """
    if not isinstance(result, BacktestResult) or not result.equity_curve:
        raise MetricsError("Se requiere un BacktestResult con curva de equity.")
    if isinstance(periods_per_year, bool) or not isinstance(periods_per_year, int) or periods_per_year <= 0:
        raise MetricsError("periods_per_year debe ser un entero positivo.")
    for name, value in (
        ("risk_free_rate_per_period", risk_free_rate_per_period),
        ("minimum_acceptable_return_per_period", minimum_acceptable_return_per_period),
    ):
        _finite_decimal(value, name)
    for name, value in (
        ("minimum_observations", minimum_observations),
        ("minimum_closed_trades", minimum_closed_trades),
        ("minimum_ratio_observations", minimum_ratio_observations),
        ("minimum_ratio_trades", minimum_ratio_trades),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise MetricsError(f"{name} debe ser un entero positivo.")

    _finite_decimal(result.manifest.starting_cash, "starting_cash")
    if result.manifest.starting_cash <= 0:
        raise MetricsError("starting_cash debe ser positivo.")
    equity_values = [point.equity for point in result.equity_curve]
    if any(not isinstance(value, Decimal) or not value.is_finite() or value <= 0 for value in equity_values):
        raise MetricsError("La curva contiene equity no positiva o no finita.")
    returns = [
        (equity_values[0] - result.manifest.starting_cash) / result.manifest.starting_cash,
        *[(current - previous) / previous for previous, current in zip(equity_values, equity_values[1:])],
    ]
    observation_count = len(returns)
    trades = _closed_trade_pnls(result.fills)
    winners = [pnl for pnl in trades if pnl > 0]
    losers = [pnl for pnl in trades if pnl < 0]
    breakeven = sum(1 for pnl in trades if pnl == 0)
    enough_returns = observation_count >= minimum_observations
    enough_ratio_returns = observation_count >= minimum_ratio_observations
    enough_trades = len(trades) >= minimum_closed_trades
    enough_ratio_trades = len(trades) >= minimum_ratio_trades

    sharpe: Decimal | None = None
    sharpe_status = "INSUFFICIENT_OBSERVATIONS"
    sortino: Decimal | None = None
    sortino_status = "INSUFFICIENT_OBSERVATIONS"
    with localcontext() as ctx:
        ctx.prec = 28
        if enough_returns and enough_ratio_returns:
            excess = [value - risk_free_rate_per_period for value in returns]
            mean_excess = sum(excess, _ZERO) / Decimal(observation_count)
            variance = sum(((value - mean_excess) ** 2 for value in excess), _ZERO) / Decimal(observation_count - 1)
            if variance > 0:
                sharpe = mean_excess / variance.sqrt() * Decimal(periods_per_year).sqrt()
                sharpe_status = "OK"
            else:
                sharpe_status = "ZERO_VOLATILITY"

            sortino_excess = [
                value - minimum_acceptable_return_per_period for value in returns
            ]
            mean_sortino_excess = sum(sortino_excess, _ZERO) / Decimal(observation_count)
            downside = [min(value, _ZERO) for value in sortino_excess]
            downside_deviation = (
                sum((value * value for value in downside), _ZERO) / Decimal(observation_count)
            ).sqrt()
            if downside_deviation > 0:
                sortino = mean_sortino_excess / downside_deviation * Decimal(periods_per_year).sqrt()
                sortino_status = "OK"
            else:
                sortino_status = "NO_DOWNSIDE_DEVIATION"

    gross_profit = sum(winners, _ZERO)
    gross_loss = abs(sum(losers, _ZERO))
    profit_factor: Decimal | None = None
    if not trades:
        profit_factor_status = "NO_CLOSED_TRADES"
    elif not enough_trades:
        profit_factor_status = "INSUFFICIENT_CLOSED_TRADES"
    elif gross_loss == 0:
        profit_factor_status = "NO_LOSING_TRADES"
    else:
        profit_factor = gross_profit / gross_loss
        profit_factor_status = "OK"

    win_rate = Decimal(len(winners)) / Decimal(len(trades)) if enough_trades and trades else None
    average_win = gross_profit / Decimal(len(winners)) if winners else None
    average_loss = gross_loss / Decimal(len(losers)) if losers else None
    payoff_ratio = None
    if enough_ratio_trades and average_win is not None and average_loss is not None and average_loss > 0:
        payoff_ratio = average_win / average_loss

    return PerformanceMetrics(
        observation_count=observation_count,
        periods_per_year=periods_per_year,
        minimum_observations=minimum_observations,
        minimum_ratio_observations=minimum_ratio_observations,
        minimum_closed_trades=minimum_closed_trades,
        minimum_ratio_trades=minimum_ratio_trades,
        risk_free_rate_per_period=risk_free_rate_per_period,
        minimum_acceptable_return_per_period=minimum_acceptable_return_per_period,
        sharpe_ratio=sharpe,
        sharpe_status=sharpe_status,
        sortino_ratio=sortino,
        sortino_status=sortino_status,
        profit_factor=profit_factor,
        profit_factor_status=profit_factor_status,
        win_rate=win_rate,
        average_win=average_win,
        average_loss=average_loss,
        payoff_ratio=payoff_ratio,
        closed_trades=len(trades),
        winning_trades=len(winners),
        losing_trades=len(losers),
        breakeven_trades=breakeven,
        max_drawdown=result.max_drawdown,
    )
