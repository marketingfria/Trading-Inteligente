"""Evaluación agregada y auditable de resultados walk-forward offline."""
from __future__ import annotations

from dataclasses import dataclass, fields
from decimal import Decimal, localcontext
import hashlib
import json
from typing import Sequence

from .backtest import BacktestError, CostModel
from .metrics import PerformanceMetrics, calculate_performance_metrics
from .results import BacktestResult, build_backtest_result
from .validation import SplitError, WalkForwardPlan, validate_walk_forward_plan


_ZERO = Decimal("0")


class WalkForwardEvaluationError(ValueError):
    """Los resultados no corresponden al plan o no permiten agregación fiable."""


@dataclass(frozen=True, slots=True)
class WalkForwardWindowEvaluation:
    window_index: int
    validation_dataset_sha256: str
    result_sha256: str
    total_return: Decimal
    max_drawdown: Decimal
    closed_trades: int
    metrics: PerformanceMetrics


@dataclass(frozen=True, slots=True)
class WalkForwardEvaluation:
    plan_sha256: str
    source_dataset_sha256: str
    window_count: int
    minimum_windows: int
    sample_status: str
    validation_windows_overlap: bool
    configuration_count: int
    maximum_configurations: int
    multiple_configuration_warning: bool
    median_return: Decimal
    return_dispersion: Decimal
    minimum_return: Decimal
    maximum_return: Decimal
    positive_window_rate: Decimal
    median_max_drawdown: Decimal
    worst_max_drawdown: Decimal
    total_closed_trades: int
    windows: tuple[WalkForwardWindowEvaluation, ...]
    evaluation_sha256: str


def _finite_decimal(value: Decimal, name: str) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise WalkForwardEvaluationError(f"{name} debe ser Decimal finito.")


def _median(values: Sequence[Decimal]) -> Decimal:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / Decimal("2")


def _population_stddev(values: Sequence[Decimal]) -> Decimal:
    if len(values) < 2:
        return _ZERO
    mean = sum(values, _ZERO) / Decimal(len(values))
    variance = sum(((value - mean) ** 2 for value in values), _ZERO) / Decimal(len(values))
    return variance.sqrt()


def _metrics_identity(metrics: PerformanceMetrics) -> dict[str, object]:
    return {
        field.name: (
            str(value) if isinstance(value, Decimal) else value
        )
        for field in fields(metrics)
        for value in (getattr(metrics, field.name),)
    }


def validate_walk_forward_evaluation(
    evaluation: WalkForwardEvaluation,
    plan: WalkForwardPlan,
) -> None:
    """Verify that a walk-forward evidence object matches its plan and digest.

    This detects inconsistent or modified evidence objects. It is an integrity
    check, not a signature or a sandbox against a caller that fabricates an
    entirely new, internally consistent evaluation.
    """
    if not isinstance(evaluation, WalkForwardEvaluation):
        raise WalkForwardEvaluationError("Se requiere WalkForwardEvaluation.")
    try:
        validate_walk_forward_plan(plan)
    except SplitError as exc:
        raise WalkForwardEvaluationError(f"Plan walk-forward inválido: {exc}") from exc

    if (
        evaluation.plan_sha256 != plan.plan_sha256
        or evaluation.source_dataset_sha256 != plan.source_dataset_sha256
        or evaluation.window_count != len(plan.windows)
        or len(evaluation.windows) != len(plan.windows)
    ):
        raise WalkForwardEvaluationError("La evidencia walk-forward no corresponde al plan completo.")

    if (
        not isinstance(evaluation.windows, tuple)
        or not evaluation.windows
        or not isinstance(evaluation.windows[0], WalkForwardWindowEvaluation)
        or not isinstance(evaluation.windows[0].metrics, PerformanceMetrics)
    ):
        raise WalkForwardEvaluationError("La evidencia walk-forward no contiene ventanas válidas.")
    for name, value in (
        ("configuration_count", evaluation.configuration_count),
        ("maximum_configurations", evaluation.maximum_configurations),
        ("minimum_windows", evaluation.minimum_windows),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise WalkForwardEvaluationError(f"{name} debe ser un entero positivo.")
    if evaluation.configuration_count > evaluation.maximum_configurations:
        raise WalkForwardEvaluationError("La evidencia declara más configuraciones que su máximo.")

    expected_overlap = plan.step_bars < plan.validation_bars
    expected_status = (
        "OVERLAPPING_VALIDATION_WINDOWS" if expected_overlap
        else "INSUFFICIENT_WINDOWS" if len(plan.windows) < evaluation.minimum_windows
        else "OK"
    )
    if (
        isinstance(evaluation.minimum_windows, bool)
        or not isinstance(evaluation.minimum_windows, int)
        or evaluation.minimum_windows < 1
        or evaluation.validation_windows_overlap != expected_overlap
        or evaluation.sample_status != expected_status
        or evaluation.multiple_configuration_warning != (evaluation.configuration_count > 1)
        or evaluation.total_closed_trades != sum(item.closed_trades for item in evaluation.windows)
    ):
        raise WalkForwardEvaluationError("Los metadatos de la evidencia walk-forward son inconsistentes.")

    reference_metrics = evaluation.windows[0].metrics
    metric_policy = (
        reference_metrics.periods_per_year,
        reference_metrics.minimum_observations,
        reference_metrics.minimum_closed_trades,
        reference_metrics.minimum_ratio_observations,
        reference_metrics.minimum_ratio_trades,
        reference_metrics.risk_free_rate_per_period,
        reference_metrics.minimum_acceptable_return_per_period,
    )
    for planned, observed in zip(plan.windows, evaluation.windows):
        if (
            observed.window_index != planned.index
            or observed.validation_dataset_sha256 != planned.validation.manifest.content_sha256
            or not isinstance(observed.metrics, PerformanceMetrics)
            or observed.closed_trades != observed.metrics.closed_trades
            or (
                observed.metrics.periods_per_year,
                observed.metrics.minimum_observations,
                observed.metrics.minimum_closed_trades,
                observed.metrics.minimum_ratio_observations,
                observed.metrics.minimum_ratio_trades,
                observed.metrics.risk_free_rate_per_period,
                observed.metrics.minimum_acceptable_return_per_period,
            ) != metric_policy
            or not isinstance(observed.result_sha256, str)
            or len(observed.result_sha256) != 64
            or any(char not in "0123456789abcdef" for char in observed.result_sha256)
        ):
            raise WalkForwardEvaluationError("Una ventana de evidencia no coincide con el plan o sus huellas.")

    identity = {
        "plan_sha256": evaluation.plan_sha256,
        "source_dataset_sha256": evaluation.source_dataset_sha256,
        "configuration_count": evaluation.configuration_count,
        "maximum_configurations": evaluation.maximum_configurations,
        "minimum_windows": evaluation.minimum_windows,
        "periods_per_year": reference_metrics.periods_per_year,
        "minimum_observations": reference_metrics.minimum_observations,
        "minimum_closed_trades": reference_metrics.minimum_closed_trades,
        "minimum_ratio_observations": reference_metrics.minimum_ratio_observations,
        "minimum_ratio_trades": reference_metrics.minimum_ratio_trades,
        "risk_free_rate_per_period": str(reference_metrics.risk_free_rate_per_period),
        "minimum_acceptable_return_per_period": str(reference_metrics.minimum_acceptable_return_per_period),
        "sample_status": evaluation.sample_status,
        "validation_windows_overlap": evaluation.validation_windows_overlap,
        "median_return": str(evaluation.median_return),
        "return_dispersion": str(evaluation.return_dispersion),
        "minimum_return": str(evaluation.minimum_return),
        "maximum_return": str(evaluation.maximum_return),
        "positive_window_rate": str(evaluation.positive_window_rate),
        "median_max_drawdown": str(evaluation.median_max_drawdown),
        "worst_max_drawdown": str(evaluation.worst_max_drawdown),
        "windows": [
            {
                "index": item.window_index,
                "dataset_sha256": item.validation_dataset_sha256,
                "result_sha256": item.result_sha256,
                "return": str(item.total_return),
                "max_drawdown": str(item.max_drawdown),
                "closed_trades": item.closed_trades,
                "metrics": _metrics_identity(item.metrics),
            }
            for item in evaluation.windows
        ],
    }
    digest = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if digest != evaluation.evaluation_sha256:
        raise WalkForwardEvaluationError("El hash de evidencia no coincide con su contenido.")


def evaluate_walk_forward_results(
    plan: WalkForwardPlan,
    results: Sequence[BacktestResult],
    *,
    periods_per_year: int,
    configuration_count: int = 1,
    maximum_configurations: int = 20,
    minimum_windows: int = 3,
    minimum_observations: int = 30,
    minimum_closed_trades: int = 1,
    minimum_ratio_observations: int = 2,
    minimum_ratio_trades: int = 1,
    risk_free_rate_per_period: Decimal = _ZERO,
    minimum_acceptable_return_per_period: Decimal = _ZERO,
) -> WalkForwardEvaluation:
    """Agrega exactamente un BacktestResult por ventana, sin reejecutar estrategias.

    Cada resultado debe haberse construido exclusivamente con el dataset de
    validación de su ventana. El llamador declara cuántas configuraciones se
    probaron en total; el módulo no puede verificar intentos externos omitidos.
    """
    try:
        validate_walk_forward_plan(plan)
    except SplitError as exc:
        raise WalkForwardEvaluationError(f"Plan walk-forward inválido: {exc}") from exc
    if not isinstance(results, (tuple, list)) or len(results) != len(plan.windows):
        raise WalkForwardEvaluationError("Debe existir exactamente un resultado por ventana.")
    for name, value in (
        ("configuration_count", configuration_count),
        ("maximum_configurations", maximum_configurations),
        ("minimum_windows", minimum_windows),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise WalkForwardEvaluationError(f"{name} debe ser un entero positivo.")
    if configuration_count > maximum_configurations:
        raise WalkForwardEvaluationError("Se supera el máximo declarado de configuraciones probadas.")

    with localcontext() as ctx:
        ctx.prec = 28
        evaluated: list[WalkForwardWindowEvaluation] = []
        common_accounting: tuple[Decimal, Decimal, Decimal, Decimal] | None = None
        for window, result in zip(plan.windows, results):
            if not isinstance(result, BacktestResult):
                raise WalkForwardEvaluationError("Cada ventana requiere un BacktestResult.")
            expected_hash = window.validation.manifest.content_sha256
            if result.manifest.dataset_sha256 != expected_hash:
                raise WalkForwardEvaluationError(
                    f"El resultado de la ventana {window.index} no corresponde a su dataset de validación."
                )
            _finite_decimal(result.total_return, "total_return")
            _finite_decimal(result.max_drawdown, "max_drawdown")
            if result.max_drawdown < 0 or result.max_drawdown > 1:
                raise WalkForwardEvaluationError("max_drawdown debe estar entre 0 y 1.")
            for name in ("starting_cash", "fee_bps_per_side", "spread_bps", "slippage_bps"):
                _finite_decimal(getattr(result.manifest, name), name)
            if result.manifest.starting_cash <= 0:
                raise WalkForwardEvaluationError("starting_cash debe ser positivo.")
            if any(getattr(result.manifest, name) < 0 for name in (
                "fee_bps_per_side", "spread_bps", "slippage_bps"
            )):
                raise WalkForwardEvaluationError("Las hipótesis de costes no pueden ser negativas.")
            accounting = (
                result.manifest.starting_cash,
                result.manifest.fee_bps_per_side,
                result.manifest.spread_bps,
                result.manifest.slippage_bps,
            )
            if common_accounting is None:
                common_accounting = accounting
            elif accounting != common_accounting:
                raise WalkForwardEvaluationError(
                    "Todas las ventanas deben usar el mismo capital inicial y modelo de costes."
                )
            if not result.equity_curve:
                raise WalkForwardEvaluationError("La curva de equity no puede estar vacía.")
            _finite_decimal(result.final_equity, "final_equity")
            if result.final_equity != result.equity_curve[-1].equity:
                raise WalkForwardEvaluationError("final_equity no coincide con el último punto de la curva.")
            expected_return = (
                result.final_equity - result.manifest.starting_cash
            ) / result.manifest.starting_cash
            if result.total_return != expected_return:
                raise WalkForwardEvaluationError("total_return no coincide con final_equity y starting_cash.")
            peak = result.manifest.starting_cash
            curve_drawdown = _ZERO
            for point in result.equity_curve:
                _finite_decimal(point.equity, "equity")
                if point.equity <= 0:
                    raise WalkForwardEvaluationError("La curva contiene equity no positiva.")
                peak = max(peak, point.equity)
                curve_drawdown = max(curve_drawdown, (peak - point.equity) / peak)
            if result.max_drawdown != curve_drawdown:
                raise WalkForwardEvaluationError("max_drawdown no coincide con la curva de equity.")
            # No basta con confiar en result_sha256: reconstruimos el resultado
            # desde las barras de validación y los fills, y comparamos el objeto
            # completo. Así se verifican también fill_ids, ledger, curva y digest.
            try:
                rebuilt_result = build_backtest_result(
                    window.validation,
                    result.fills,
                    starting_cash=result.manifest.starting_cash,
                    costs=CostModel(
                        fee_bps_per_side=result.manifest.fee_bps_per_side,
                        spread_bps=result.manifest.spread_bps,
                        slippage_bps=result.manifest.slippage_bps,
                    ),
                )
            except (BacktestError, TypeError, ValueError, AttributeError) as exc:
                raise WalkForwardEvaluationError(
                    f"El resultado de la ventana {window.index} no se puede reconstruir: {exc}"
                ) from exc
            if rebuilt_result != result:
                raise WalkForwardEvaluationError(
                    f"El resultado de la ventana {window.index} no coincide con su reconstrucción íntegra."
                )
            metrics = calculate_performance_metrics(
                result,
                periods_per_year=periods_per_year,
                minimum_observations=minimum_observations,
                minimum_closed_trades=minimum_closed_trades,
                minimum_ratio_observations=minimum_ratio_observations,
                minimum_ratio_trades=minimum_ratio_trades,
                risk_free_rate_per_period=risk_free_rate_per_period,
                minimum_acceptable_return_per_period=minimum_acceptable_return_per_period,
            )
            evaluated.append(WalkForwardWindowEvaluation(
                window_index=window.index,
                validation_dataset_sha256=expected_hash,
                result_sha256=result.manifest.result_sha256,
                total_return=result.total_return,
                max_drawdown=result.max_drawdown,
                closed_trades=metrics.closed_trades,
                metrics=metrics,
            ))

        returns = [item.total_return for item in evaluated]
        drawdowns = [item.max_drawdown for item in evaluated]
        overlap = plan.step_bars < plan.validation_bars
        if overlap:
            sample_status = "OVERLAPPING_VALIDATION_WINDOWS"
        elif len(evaluated) < minimum_windows:
            sample_status = "INSUFFICIENT_WINDOWS"
        else:
            sample_status = "OK"

        median_return = _median(returns)
        dispersion = _population_stddev(returns)
        median_drawdown = _median(drawdowns)
        positive_rate = Decimal(sum(value > 0 for value in returns)) / Decimal(len(returns))
        identity = {
            "plan_sha256": plan.plan_sha256,
            "source_dataset_sha256": plan.source_dataset_sha256,
            "configuration_count": configuration_count,
            "maximum_configurations": maximum_configurations,
            "minimum_windows": minimum_windows,
            "periods_per_year": periods_per_year,
            "minimum_observations": minimum_observations,
            "minimum_closed_trades": minimum_closed_trades,
            "minimum_ratio_observations": minimum_ratio_observations,
            "minimum_ratio_trades": minimum_ratio_trades,
            "risk_free_rate_per_period": str(risk_free_rate_per_period),
            "minimum_acceptable_return_per_period": str(minimum_acceptable_return_per_period),
            "sample_status": sample_status,
            "validation_windows_overlap": overlap,
            "median_return": str(median_return),
            "return_dispersion": str(dispersion),
            "minimum_return": str(min(returns)),
            "maximum_return": str(max(returns)),
            "positive_window_rate": str(positive_rate),
            "median_max_drawdown": str(median_drawdown),
            "worst_max_drawdown": str(max(drawdowns)),
            "windows": [
                {
                    "index": item.window_index,
                    "dataset_sha256": item.validation_dataset_sha256,
                    "result_sha256": item.result_sha256,
                    "return": str(item.total_return),
                    "max_drawdown": str(item.max_drawdown),
                    "closed_trades": item.closed_trades,
                    "metrics": _metrics_identity(item.metrics),
                }
                for item in evaluated
            ],
        }
        digest = hashlib.sha256(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        return WalkForwardEvaluation(
            plan_sha256=plan.plan_sha256,
            source_dataset_sha256=plan.source_dataset_sha256,
            window_count=len(evaluated),
            minimum_windows=minimum_windows,
            sample_status=sample_status,
            validation_windows_overlap=overlap,
            configuration_count=configuration_count,
            maximum_configurations=maximum_configurations,
            multiple_configuration_warning=configuration_count > 1,
            median_return=median_return,
            return_dispersion=dispersion,
            minimum_return=min(returns),
            maximum_return=max(returns),
            positive_window_rate=positive_rate,
            median_max_drawdown=median_drawdown,
            worst_max_drawdown=max(drawdowns),
            total_closed_trades=sum(item.closed_trades for item in evaluated),
            windows=tuple(evaluated),
            evaluation_sha256=digest,
        )
