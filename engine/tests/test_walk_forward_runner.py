from dataclasses import replace
from datetime import timedelta, timezone
from decimal import Decimal

import pytest

from trading_engine.backtest import BacktestError, CostModel, MarketSignal, SignalAction
from trading_engine.validation import build_walk_forward_plan
from trading_engine.ohlcv import validate_ohlcv_dataset
from trading_engine.walk_forward_runner import run_walk_forward_backtest

from test_validation import make_dataset, make_development_set
from test_backtest import CAPTURED, START, bar


COSTS = CostModel(
    fee_bps_per_side=Decimal("10"),
    spread_bps=Decimal("4"),
    slippage_bps=Decimal("3"),
)


class AlternatingFittedStrategy:
    def generate_signal(self, bar, *, has_open_position):
        if has_open_position:
            return MarketSignal(SignalAction.EXIT_LONG, bar.close_time)
        return MarketSignal(SignalAction.ENTER_LONG, bar.close_time, Decimal("1"))


class AlternatingStrategy:
    def __init__(self, fitted_hashes):
        self.fitted_hashes = fitted_hashes

    def fit(self, training_data):
        self.fitted_hashes.append(training_data.manifest.content_sha256)
        return AlternatingFittedStrategy()


def make_plan():
    return build_walk_forward_plan(
        make_development_set(make_dataset(30)),
        train_bars=10,
        validation_bars=4,
        step_bars=4,
    )


def test_runner_fits_fresh_strategy_on_train_and_evaluates_only_validation():
    plan = make_plan()
    fitted_hashes = []
    run = run_walk_forward_backtest(
        plan,
        lambda: AlternatingStrategy(fitted_hashes),
        starting_cash=Decimal("1000"),
        costs=COSTS,
        periods_per_year=525600,
        minimum_windows=3,
        minimum_observations=2,
        minimum_closed_trades=1,
        minimum_ratio_observations=2,
    )

    assert run.plan_sha256 == plan.plan_sha256
    assert len(run.windows) == len(plan.windows)
    assert fitted_hashes == [
        window.train.manifest.content_sha256 for window in plan.windows
    ]
    for actual, planned in zip(run.windows, plan.windows):
        assert actual.training_dataset_sha256 == planned.train.manifest.content_sha256
        assert actual.validation_dataset_sha256 == planned.validation.manifest.content_sha256
        assert actual.result.manifest.dataset_sha256 == planned.validation.manifest.content_sha256
        assert actual.result.manifest.starting_cash == Decimal("1000")
        assert actual.result.manifest.fee_bps_per_side == COSTS.fee_bps_per_side
        assert len(actual.result.fills) >= 2
    assert run.evaluation.window_count == len(plan.windows)
    assert run.evaluation.total_closed_trades == len(plan.windows)


def test_runner_restarts_strategy_state_for_each_window():
    plan = make_plan()
    instances = []

    def factory():
        strategy = AlternatingStrategy([])
        instances.append(strategy)
        return strategy

    run_walk_forward_backtest(
        plan,
        factory,
        starting_cash=Decimal("1000"),
        costs=COSTS,
        periods_per_year=525600,
        minimum_windows=3,
        minimum_observations=2,
        minimum_closed_trades=1,
        minimum_ratio_observations=2,
    )
    assert len(instances) == len(plan.windows)
    assert len({id(item) for item in instances}) == len(instances)


def test_training_mean_reference_strategy_uses_only_training_closes():
    from trading_engine.reference_strategies import TrainingMeanThresholdFactory

    plan = make_plan()
    fitted = TrainingMeanThresholdFactory().fit(plan.windows[0].train)
    expected = sum(
        (bar.close for bar in plan.windows[0].train.bars), Decimal("0")
    ) / Decimal(len(plan.windows[0].train.bars))
    assert fitted.threshold == expected
    assert fitted.threshold == Decimal("102")


def test_higher_execution_costs_reduce_or_preserve_final_equity():
    plan = make_plan()
    low_costs = CostModel(
        fee_bps_per_side=Decimal("1"),
        spread_bps=Decimal("0"),
        slippage_bps=Decimal("0"),
    )
    high_costs = CostModel(
        fee_bps_per_side=Decimal("30"),
        spread_bps=Decimal("20"),
        slippage_bps=Decimal("20"),
    )
    low = run_walk_forward_backtest(
        plan, lambda: AlternatingStrategy([]),
        starting_cash=Decimal("1000"), costs=low_costs,
        periods_per_year=525600, minimum_windows=3,
        minimum_observations=2, minimum_closed_trades=1,
        minimum_ratio_observations=2,
    )
    high = run_walk_forward_backtest(
        plan, lambda: AlternatingStrategy([]),
        starting_cash=Decimal("1000"), costs=high_costs,
        periods_per_year=525600, minimum_windows=3,
        minimum_observations=2, minimum_closed_trades=1,
        minimum_ratio_observations=2,
    )
    for low_window, high_window in zip(low.windows, high.windows):
        assert high_window.result.final_equity <= low_window.result.final_equity
        assert high_window.result.final_ledger.fees_paid >= low_window.result.final_ledger.fees_paid


class EnterThenHoldFittedStrategy:
    def __init__(self):
        self.entered_once = False
        self.exited_once = False

    def generate_signal(self, bar, *, has_open_position):
        if has_open_position and not self.exited_once:
            self.exited_once = True
            return MarketSignal(SignalAction.EXIT_LONG, bar.close_time)
        if not has_open_position and (not self.entered_once or self.exited_once):
            self.entered_once = True
            return MarketSignal(SignalAction.ENTER_LONG, bar.close_time, Decimal("1"))
        return None


class EnterThenHoldStrategy:
    def fit(self, training_data):
        return EnterThenHoldFittedStrategy()


def test_runner_does_not_force_close_position_at_validation_boundary():
    plan = make_plan()
    run = run_walk_forward_backtest(
        plan, EnterThenHoldStrategy,
        starting_cash=Decimal("1000"), costs=COSTS,
        periods_per_year=525600, minimum_windows=3,
        minimum_observations=2, minimum_closed_trades=1,
        minimum_ratio_observations=2,
    )
    for window in run.windows:
        assert len(window.result.fills) == 3
        assert window.result.final_ledger.quantity == Decimal("1")
        assert run.evaluation.total_closed_trades == len(run.windows)


def test_runner_rejects_reused_trainable_strategy_instance():
    plan = make_plan()
    shared = AlternatingStrategy([])

    with pytest.raises(BacktestError, match="instancia nueva por ventana"):
        run_walk_forward_backtest(
            plan, lambda: shared,
            starting_cash=Decimal("1000"), costs=COSTS,
            periods_per_year=525600, minimum_windows=3,
            minimum_observations=2, minimum_closed_trades=1,
            minimum_ratio_observations=2,
        )


def test_runner_rejects_reused_fitted_strategy_instance():
    plan = make_plan()
    shared_fitted = AlternatingFittedStrategy()

    class ReusingFittedStrategy:
        def fit(self, training_data):
            return shared_fitted

    with pytest.raises(BacktestError, match="instancia ajustada nueva por ventana"):
        run_walk_forward_backtest(
            plan, ReusingFittedStrategy,
            starting_cash=Decimal("1000"), costs=COSTS,
            periods_per_year=525600, minimum_windows=3,
            minimum_observations=2, minimum_closed_trades=1,
            minimum_ratio_observations=2,
        )



def test_runner_rejects_manually_assembled_temporally_overlapping_window():
    plan = make_plan()
    first = plan.windows[0]
    overlapping = replace(first, validation=make_dataset(4))
    altered_plan = replace(plan, windows=(overlapping, *plan.windows[1:]))

    with pytest.raises(BacktestError, match="solapan"):
        run_walk_forward_backtest(
            altered_plan, lambda: AlternatingStrategy([]),
            starting_cash=Decimal("1000"), costs=COSTS,
            periods_per_year=525600, minimum_windows=3,
            minimum_observations=2, minimum_closed_trades=1,
            minimum_ratio_observations=2,
        )


def test_runner_rejects_dataset_manifest_hash_tampering():
    plan = make_plan()
    first = plan.windows[0]
    forged_manifest = replace(first.train.manifest, content_sha256="0" * 64)
    forged_train = replace(first.train, manifest=forged_manifest)
    forged_window = replace(first, train=forged_train)
    altered_plan = replace(plan, windows=(forged_window, *plan.windows[1:]))

    with pytest.raises(BacktestError, match="hash del dataset"):
        run_walk_forward_backtest(
            altered_plan, lambda: AlternatingStrategy([]),
            starting_cash=Decimal("1000"), costs=COSTS,
            periods_per_year=525600, minimum_windows=3,
            minimum_observations=2, minimum_closed_trades=1,
            minimum_ratio_observations=2,
        )


def test_runner_rejects_window_index_metadata_tampering():
    plan = make_plan()
    first = replace(plan.windows[0], validation_end_index=999)
    altered_plan = replace(plan, windows=(first, *plan.windows[1:]))

    with pytest.raises(BacktestError, match="índices de la ventana"):
        run_walk_forward_backtest(
            altered_plan, lambda: AlternatingStrategy([]),
            starting_cash=Decimal("1000"), costs=COSTS,
            periods_per_year=525600, minimum_windows=3,
            minimum_observations=2, minimum_closed_trades=1,
            minimum_ratio_observations=2,
        )



def make_plan_with_purge_and_embargo():
    return build_walk_forward_plan(
        make_development_set(make_dataset(40)),
        train_bars=10,
        validation_bars=4,
        step_bars=4,
        purge_bars=1,
        embargo_bars=2,
    )


def test_runner_accepts_valid_plan_with_purge_and_embargo():
    plan = make_plan_with_purge_and_embargo()
    run = run_walk_forward_backtest(
        plan, lambda: AlternatingStrategy([]),
        starting_cash=Decimal("1000"), costs=COSTS,
        periods_per_year=525600, minimum_windows=3,
        minimum_observations=2, minimum_closed_trades=1,
        minimum_ratio_observations=2,
    )
    assert len(run.windows) == len(plan.windows)
    assert plan.windows[0].excluded_open_times
    assert len(plan.windows[0].excluded_open_times) == 4


def test_runner_rejects_excluded_timestamp_outside_interval_cadence():
    plan = make_plan_with_purge_and_embargo()
    first = plan.windows[0]
    altered_times = (
        first.excluded_open_times[0] + timedelta(seconds=1),
        *first.excluded_open_times[1:],
    )
    altered_window = replace(first, excluded_open_times=altered_times)
    altered_plan = replace(plan, windows=(altered_window, *plan.windows[1:]))

    with pytest.raises(BacktestError, match="cadencia UTC"):
        run_walk_forward_backtest(
            altered_plan, lambda: AlternatingStrategy([]),
            starting_cash=Decimal("1000"), costs=COSTS,
            periods_per_year=525600, minimum_windows=3,
            minimum_observations=2, minimum_closed_trades=1,
            minimum_ratio_observations=2,
        )


def test_runner_rejects_non_utc_excluded_timestamps():
    plan = make_plan_with_purge_and_embargo()
    first = plan.windows[0]
    altered_times = (
        first.excluded_open_times[0].astimezone(timezone(timedelta(hours=1))),
        *first.excluded_open_times[1:],
    )
    altered_window = replace(first, excluded_open_times=altered_times)
    altered_plan = replace(plan, windows=(altered_window, *plan.windows[1:]))

    with pytest.raises(BacktestError, match="datetime UTC"):
        run_walk_forward_backtest(
            altered_plan, lambda: AlternatingStrategy([]),
            starting_cash=Decimal("1000"), costs=COSTS,
            periods_per_year=525600, minimum_windows=3,
            minimum_observations=2, minimum_closed_trades=1,
            minimum_ratio_observations=2,
        )



def test_runner_accepts_aligned_source_dataset_with_declared_gaps():
    bars = [bar(index) for index in range(40) if index not in {10, 12}]
    dataset = validate_ohlcv_dataset(
        bars,
        requested_start=START,
        requested_end=START + timedelta(minutes=41),
        captured_at=CAPTURED,
        allow_gaps=True,
    )
    plan = build_walk_forward_plan(
        make_development_set(dataset),
        train_bars=10,
        validation_bars=4,
        step_bars=4,
        purge_bars=1,
        embargo_bars=2,
    )

    run = run_walk_forward_backtest(
        plan, lambda: AlternatingStrategy([]),
        starting_cash=Decimal("1000"), costs=COSTS,
        periods_per_year=525600, minimum_windows=3,
        minimum_observations=2, minimum_closed_trades=1,
        minimum_ratio_observations=2,
    )
    assert len(run.windows) == len(plan.windows)
