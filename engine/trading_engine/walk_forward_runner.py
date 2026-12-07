"""Ejecución walk-forward offline con ajuste exclusivo en train."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Callable, Protocol

from .backtest import (
    BacktestError,
    CostModel,
    MarketSignal,
    SimulationLedger,
    execute_signal_at_next_open,
    iter_causal_pairs,
)
from .ohlcv import OHLCVBar, ValidatedDataset
from .results import BacktestResult, build_backtest_result
from .validation import SplitError, WalkForwardPlan, validate_walk_forward_plan
from .walk_forward import (
    WalkForwardEvaluation,
    evaluate_walk_forward_results,
)


class FittedStrategy(Protocol):
    """Estrategia ya ajustada; recibe solo la barra actual y estado de posición."""

    def generate_signal(
        self, bar: OHLCVBar, *, has_open_position: bool
    ) -> MarketSignal | None: ...


class TrainableStrategy(Protocol):
    """La estrategia se ajusta únicamente con el dataset train de una ventana."""

    def fit(self, training_data: ValidatedDataset) -> FittedStrategy: ...


@dataclass(frozen=True, slots=True)
class WalkForwardWindowRun:
    window_index: int
    training_dataset_sha256: str
    validation_dataset_sha256: str
    result: BacktestResult


@dataclass(frozen=True, slots=True)
class WalkForwardBacktestRun:
    plan_sha256: str
    windows: tuple[WalkForwardWindowRun, ...]
    evaluation: WalkForwardEvaluation


def _run_validation_window(
    validation: ValidatedDataset,
    fitted: FittedStrategy,
    *,
    starting_cash: Decimal,
    costs: CostModel,
) -> BacktestResult:
    ledger = SimulationLedger(starting_cash)
    fills = []
    for signal_bar, execution_bar in iter_causal_pairs(validation):
        signal = fitted.generate_signal(
            signal_bar, has_open_position=ledger.quantity > 0
        )
        if signal is None:
            continue
        if not isinstance(signal, MarketSignal):
            raise BacktestError("La estrategia debe devolver MarketSignal o None.")
        if signal.generated_at != signal_bar.close_time:
            raise BacktestError("La señal debe usar el cierre de la barra actual.")
        fill, ledger = execute_signal_at_next_open(
            signal, signal_bar, execution_bar, costs, ledger
        )
        fills.append(fill)
    return build_backtest_result(
        validation, fills, starting_cash=starting_cash, costs=costs
    )


def run_walk_forward_backtest(
    plan: WalkForwardPlan,
    strategy_factory: Callable[[], TrainableStrategy],
    *,
    starting_cash: Decimal,
    costs: CostModel,
    periods_per_year: int,
    configuration_count: int = 1,
    maximum_configurations: int = 20,
    minimum_windows: int = 3,
    minimum_observations: int = 30,
    minimum_closed_trades: int = 1,
    minimum_ratio_observations: int = 2,
    minimum_ratio_trades: int = 1,
    risk_free_rate_per_period: Decimal = Decimal("0"),
    minimum_acceptable_return_per_period: Decimal = Decimal("0"),
) -> WalkForwardBacktestRun:
    """Ajusta una instancia nueva en cada train y simula solo su validation.

    El holdout final no forma parte del plan y no puede llegar a esta función.
    Las señales se generan al cierre y se ejecutan en la apertura siguiente.
    No se fuerza el cierre de posiciones al final de una ventana.
    """
    try:
        validate_walk_forward_plan(plan)
    except SplitError as exc:
        raise BacktestError(f"Plan walk-forward inválido: {exc}") from exc
    if not callable(strategy_factory):
        raise BacktestError("strategy_factory debe ser invocable.")
    runs: list[WalkForwardWindowRun] = []
    results: list[BacktestResult] = []
    strategy_instances: list[TrainableStrategy] = []
    fitted_instances: list[FittedStrategy] = []
    for window in plan.windows:
        strategy = strategy_factory()
        if any(strategy is previous for previous in strategy_instances):
            raise BacktestError(
                "strategy_factory debe devolver una instancia nueva por ventana."
            )
        strategy_instances.append(strategy)
        if not hasattr(strategy, "fit") or not callable(strategy.fit):
            raise BacktestError("La estrategia debe implementar fit(training_data).")
        fitted = strategy.fit(window.train)
        if any(fitted is previous for previous in fitted_instances):
            raise BacktestError(
                "fit debe devolver una instancia ajustada nueva por ventana."
            )
        fitted_instances.append(fitted)
        if not hasattr(fitted, "generate_signal") or not callable(fitted.generate_signal):
            raise BacktestError("fit debe devolver una estrategia con generate_signal.")
        result = _run_validation_window(
            window.validation, fitted, starting_cash=starting_cash, costs=costs
        )
        results.append(result)
        runs.append(WalkForwardWindowRun(
            window_index=window.index,
            training_dataset_sha256=window.train.manifest.content_sha256,
            validation_dataset_sha256=window.validation.manifest.content_sha256,
            result=result,
        ))

    evaluation = evaluate_walk_forward_results(
        plan,
        results,
        periods_per_year=periods_per_year,
        configuration_count=configuration_count,
        maximum_configurations=maximum_configurations,
        minimum_windows=minimum_windows,
        minimum_observations=minimum_observations,
        minimum_closed_trades=minimum_closed_trades,
        minimum_ratio_observations=minimum_ratio_observations,
        minimum_ratio_trades=minimum_ratio_trades,
        risk_free_rate_per_period=risk_free_rate_per_period,
        minimum_acceptable_return_per_period=minimum_acceptable_return_per_period,
    )
    return WalkForwardBacktestRun(
        plan_sha256=plan.plan_sha256,
        windows=tuple(runs),
        evaluation=evaluation,
    )

def run_authenticated_walk_forward_backtest(
    authenticated_plan,
    strategy_factory: Callable[[], TrainableStrategy],
    *,
    trusted_public_keys,
    replay_protection_store,
    starting_cash: Decimal,
    costs: CostModel,
    periods_per_year: int,
    raw_payload: bytes | None = None,
    **evaluation_options: object,
) -> WalkForwardBacktestRun:
    """Reverify signed provenance before fitting or simulating any window.

    Use this entry point when the backtest requires authenticated source data.
    The ordinary runner remains available for explicitly unverified research.
    """
    from .authenticated_walk_forward import (
        AuthenticatedWalkForwardError,
        validate_authenticated_walk_forward_plan,
    )

    try:
        validate_authenticated_walk_forward_plan(
            authenticated_plan,
            trusted_public_keys=trusted_public_keys,
            raw_payload=raw_payload,
        )
    except AuthenticatedWalkForwardError as exc:
        raise BacktestError(
            f"Backtest bloqueado: procedencia de origen no autenticada: {exc}"
        ) from exc
    if replay_protection_store is None or not callable(getattr(replay_protection_store, "claim", None)):
        raise BacktestError("Backtest bloqueado: se requiere un almacén anti-replay persistente.")
    try:
        replay_protection_store.claim(
            authenticated_plan.source_manifest,
            dataset_sha256=authenticated_plan.source_dataset.manifest.content_sha256,
        )
    except Exception as exc:
        raise BacktestError(f"Backtest bloqueado por protección anti-replay: {exc}") from exc
    return run_walk_forward_backtest(
        authenticated_plan.plan,
        strategy_factory,
        starting_cash=starting_cash,
        costs=costs,
        periods_per_year=periods_per_year,
        **evaluation_options,
    )



def run_authenticated_walk_forward_backtest_from_store(
    authenticated_plan,
    strategy_factory: Callable[[], TrainableStrategy],
    *,
    trusted_key_store,
    replay_protection_store,
    starting_cash: Decimal,
    costs: CostModel,
    periods_per_year: int,
    raw_payload: bytes | None = None,
    **evaluation_options: object,
) -> WalkForwardBacktestRun:
    """Secure runner: reload trusted keys, verify provenance, then claim replay ID.

    This is the preferred entry point for workflows that require authenticated
    provenance. The caller cannot supply an ad-hoc public-key mapping.
    """
    from .authenticated_walk_forward import (
        AuthenticatedWalkForwardError,
        validate_authenticated_walk_forward_plan_from_store,
    )

    try:
        validate_authenticated_walk_forward_plan_from_store(
            authenticated_plan,
            trusted_key_store=trusted_key_store,
            raw_payload=raw_payload,
        )
    except AuthenticatedWalkForwardError as exc:
        raise BacktestError(
            f"Backtest bloqueado: procedencia de origen no autenticada: {exc}"
        ) from exc
    if replay_protection_store is None or not callable(
        getattr(replay_protection_store, "claim", None)
    ):
        raise BacktestError(
            "Backtest bloqueado: se requiere un almacén anti-replay persistente."
        )
    try:
        replay_protection_store.claim(
            authenticated_plan.source_manifest,
            dataset_sha256=authenticated_plan.source_dataset.manifest.content_sha256,
        )
    except Exception as exc:
        raise BacktestError(
            f"Backtest bloqueado por protección anti-replay: {exc}"
        ) from exc
    return run_walk_forward_backtest(
        authenticated_plan.plan,
        strategy_factory,
        starting_cash=starting_cash,
        costs=costs,
        periods_per_year=periods_per_year,
        **evaluation_options,
    )
