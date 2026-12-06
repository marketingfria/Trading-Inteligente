import pytest

from trading_engine.validation import SplitError, build_walk_forward_plan

from test_validation import make_dataset


def test_walk_forward_plan_is_chronological_disjoint_and_reproducible():
    data = make_dataset(40)
    plan = build_walk_forward_plan(
        data,
        train_bars=12,
        validation_bars=5,
        step_bars=8,
        purge_bars=1,
        embargo_bars=2,
    )
    assert len(plan.windows) == 3
    assert plan.source_dataset_sha256 == data.manifest.content_sha256
    assert plan.plan_sha256 == build_walk_forward_plan(
        data,
        train_bars=12,
        validation_bars=5,
        step_bars=8,
        purge_bars=1,
        embargo_bars=2,
    ).plan_sha256

    first = plan.windows[0]
    assert first.train.manifest.bar_count == 11
    assert first.validation.manifest.bar_count == 5
    assert first.train.bars[-1].close_time < first.validation.bars[0].open_time
    assert first.excluded_open_times == (
        data.bars[11].open_time,
        data.bars[12].open_time,
        data.bars[13].open_time,
        data.bars[14].open_time,
    )
    assert first.window_sha256


def test_walk_forward_rolling_windows_advance_by_configured_step():
    plan = build_walk_forward_plan(
        make_dataset(30),
        train_bars=10,
        validation_bars=4,
        step_bars=5,
    )
    assert len(plan.windows) == 4
    assert [w.train_start_index for w in plan.windows] == [0, 5, 10, 15]
    assert [w.validation_start_index for w in plan.windows] == [10, 15, 20, 25]


def test_walk_forward_can_limit_number_of_windows():
    plan = build_walk_forward_plan(
        make_dataset(50),
        train_bars=10,
        validation_bars=5,
        step_bars=5,
        max_windows=2,
    )
    assert len(plan.windows) == 2


@pytest.mark.parametrize(
    "kwargs",
    [
        {"train_bars": 0, "validation_bars": 4, "step_bars": 1},
        {"train_bars": 10, "validation_bars": 0, "step_bars": 1},
        {"train_bars": 10, "validation_bars": 4, "step_bars": 0},
        {"train_bars": 10, "validation_bars": 4, "step_bars": 1, "purge_bars": -1},
        {"train_bars": 3, "validation_bars": 4, "step_bars": 1, "purge_bars": 3},
        {"train_bars": 10, "validation_bars": 4, "step_bars": 1, "max_windows": 0},
    ],
)
def test_walk_forward_rejects_invalid_window_parameters(kwargs):
    with pytest.raises(SplitError):
        build_walk_forward_plan(make_dataset(30), **kwargs)


def test_walk_forward_rejects_insufficient_dataset():
    with pytest.raises(SplitError, match="insuficiente"):
        build_walk_forward_plan(
            make_dataset(10),
            train_bars=8,
            validation_bars=4,
            step_bars=2,
        )
