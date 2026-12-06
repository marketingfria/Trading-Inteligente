from decimal import Decimal

from trading_engine.backtest import CostModel, MarketSignal, SignalAction
from trading_engine.validation import build_walk_forward_plan
from trading_engine.walk_forward_runner import run_walk_forward_backtest

from test_validation import make_dataset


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
        make_dataset(30),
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
