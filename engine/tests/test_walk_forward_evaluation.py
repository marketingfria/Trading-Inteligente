from decimal import Decimal

import pytest

from trading_engine.backtest import CostModel
from trading_engine.results import build_backtest_result
from trading_engine.validation import build_walk_forward_plan
from trading_engine.walk_forward import (
    WalkForwardEvaluationError,
    evaluate_walk_forward_results,
)

from test_validation import make_dataset, make_development_set


COSTS = CostModel(
    fee_bps_per_side=Decimal("10"),
    spread_bps=Decimal("4"),
    slippage_bps=Decimal("3"),
)


def make_plan(*, step_bars=4):
    return build_walk_forward_plan(
        make_development_set(make_dataset(30)),
        train_bars=10,
        validation_bars=4,
        step_bars=step_bars,
    )


def make_results(plan):
    return [
        build_backtest_result(
            window.validation,
            [],
            starting_cash=Decimal("1000"),
            costs=COSTS,
        )
        for window in plan.windows
    ]


def test_walk_forward_aggregation_is_reproducible_and_checks_dataset_identity():
    plan = make_plan()
    results = make_results(plan)
    kwargs = {
        "periods_per_year": 525600,
        "minimum_windows": 3,
        "minimum_observations": 2,
        "minimum_ratio_observations": 2,
    }
    report = evaluate_walk_forward_results(plan, results, **kwargs)
    repeated = evaluate_walk_forward_results(plan, results, **kwargs)

    assert report.window_count == len(plan.windows)
    assert report.sample_status == "OK"
    assert not report.validation_windows_overlap
    assert report.median_return == Decimal("0")
    assert report.return_dispersion == Decimal("0")
    assert report.positive_window_rate == Decimal("0")
    assert report.worst_max_drawdown == Decimal("0")
    assert report.total_closed_trades == 0
    assert report.evaluation_sha256 == repeated.evaluation_sha256
    assert len(report.evaluation_sha256) == 64


def test_overlapping_validation_windows_are_explicitly_flagged():
    plan = make_plan(step_bars=2)
    report = evaluate_walk_forward_results(
        plan,
        make_results(plan),
        periods_per_year=365,
        minimum_observations=2,
        minimum_ratio_observations=2,
    )
    assert report.validation_windows_overlap
    assert report.sample_status == "OVERLAPPING_VALIDATION_WINDOWS"


def test_walk_forward_report_warns_when_multiple_configurations_were_tested():
    plan = make_plan()
    report = evaluate_walk_forward_results(
        plan,
        make_results(plan),
        periods_per_year=365,
        configuration_count=4,
        minimum_observations=2,
        minimum_ratio_observations=2,
    )
    assert report.multiple_configuration_warning
    assert report.configuration_count == 4


@pytest.mark.parametrize(
    "kwargs",
    [
        {"configuration_count": 0},
        {"maximum_configurations": 0},
        {"minimum_windows": 0},
        {"configuration_count": 3, "maximum_configurations": 2},
    ],
)
def test_walk_forward_report_rejects_invalid_governance_parameters(kwargs):
    plan = make_plan()
    with pytest.raises(WalkForwardEvaluationError):
        evaluate_walk_forward_results(
            plan,
            make_results(plan),
            periods_per_year=365,
            **kwargs,
        )


def test_walk_forward_report_rejects_missing_or_mismatched_results():
    plan = make_plan()
    results = make_results(plan)
    with pytest.raises(WalkForwardEvaluationError, match="exactamente un resultado"):
        evaluate_walk_forward_results(plan, results[:-1], periods_per_year=365)
    with pytest.raises(WalkForwardEvaluationError, match="no corresponde"):
        evaluate_walk_forward_results(
            plan,
            [results[1], results[0], *results[2:]],
            periods_per_year=365,
        )

def test_evaluation_hash_includes_metric_annualization_conventions():
    plan = make_plan()
    results = make_results(plan)
    first = evaluate_walk_forward_results(
        plan,
        results,
        periods_per_year=365,
        minimum_observations=2,
        minimum_ratio_observations=2,
    )
    second = evaluate_walk_forward_results(
        plan,
        results,
        periods_per_year=525600,
        minimum_observations=2,
        minimum_ratio_observations=2,
    )
    assert first.evaluation_sha256 != second.evaluation_sha256


def test_walk_forward_report_rejects_inconsistent_total_return():
    from dataclasses import replace

    plan = make_plan()
    results = make_results(plan)
    results[0] = replace(results[0], total_return=Decimal("0.25"))
    with pytest.raises(WalkForwardEvaluationError, match="no coincide"):
        evaluate_walk_forward_results(
            plan,
            results,
            periods_per_year=365,
            minimum_observations=2,
            minimum_ratio_observations=2,
        )

def test_walk_forward_report_rejects_different_cost_assumptions_between_windows():
    from dataclasses import replace

    plan = make_plan()
    results = make_results(plan)
    changed_manifest = replace(
        results[1].manifest,
        fee_bps_per_side=Decimal("25"),
    )
    results[1] = replace(results[1], manifest=changed_manifest)
    with pytest.raises(WalkForwardEvaluationError, match="mismo capital inicial y modelo de costes"):
        evaluate_walk_forward_results(
            plan,
            results,
            periods_per_year=365,
            minimum_observations=2,
            minimum_ratio_observations=2,
        )


def test_walk_forward_report_rejects_drawdown_inconsistent_with_equity_curve():
    from dataclasses import replace

    plan = make_plan()
    results = make_results(plan)
    results[0] = replace(results[0], max_drawdown=Decimal("0.10"))
    with pytest.raises(WalkForwardEvaluationError, match="max_drawdown no coincide"):
        evaluate_walk_forward_results(
            plan,
            results,
            periods_per_year=365,
            minimum_observations=2,
            minimum_ratio_observations=2,
        )



def test_standalone_evaluator_rejects_tampered_walk_forward_plan():
    from dataclasses import replace

    plan = make_plan()
    altered_window = replace(plan.windows[0], validation_end_index=999)
    altered_plan = replace(
        plan,
        windows=(altered_window, *plan.windows[1:]),
    )

    with pytest.raises(WalkForwardEvaluationError, match="Plan walk-forward inválido"):
        evaluate_walk_forward_results(
            altered_plan,
            make_results(plan),
            periods_per_year=365,
        )


@pytest.mark.parametrize("tamper", ["result_sha256", "fill_ids", "equity_cash"])
def test_evaluator_rejects_tampered_result_integrity(tamper):
    from dataclasses import replace

    plan = make_plan()
    results = make_results(plan)
    original = results[0]
    if tamper == "result_sha256":
        forged_manifest = replace(original.manifest, result_sha256="0" * 64)
        results[0] = replace(original, manifest=forged_manifest)
    elif tamper == "fill_ids":
        forged_manifest = replace(original.manifest, fill_ids=("forged-fill-id",))
        results[0] = replace(original, manifest=forged_manifest)
    else:
        forged_point = replace(original.equity_curve[0], cash=Decimal("999"))
        results[0] = replace(
            original,
            equity_curve=(forged_point, *original.equity_curve[1:]),
        )

    with pytest.raises(WalkForwardEvaluationError, match="reconstrucción íntegra"):
        evaluate_walk_forward_results(
            plan,
            results,
            periods_per_year=365,
            minimum_observations=2,
            minimum_ratio_observations=2,
        )
