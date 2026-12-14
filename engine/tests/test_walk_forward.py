from dataclasses import replace
from datetime import timedelta

import pytest

from trading_engine.ohlcv import ohlcv_bar_sha256
from trading_engine.validation import SplitError, build_walk_forward_plan, validate_walk_forward_plan

from test_validation import make_dataset, make_development_set


def test_walk_forward_plan_is_chronological_disjoint_and_reproducible():
    data = make_dataset(40)
    development = make_development_set(data)
    plan = build_walk_forward_plan(
        development,
        train_bars=12,
        validation_bars=5,
        step_bars=8,
        purge_bars=1,
        embargo_bars=2,
    )
    assert len(plan.windows) == 3
    assert plan.source_dataset_sha256 == development.dataset.manifest.content_sha256
    assert plan.reserved_holdout_sha256 == development.holdout_dataset_sha256
    assert plan.plan_sha256 == build_walk_forward_plan(
        development,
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
        make_development_set(make_dataset(30)),
        train_bars=10,
        validation_bars=4,
        step_bars=5,
    )
    assert len(plan.windows) == 3
    assert [w.train_start_index for w in plan.windows] == [0, 5, 10]
    assert [w.validation_start_index for w in plan.windows] == [10, 15, 20]


def test_walk_forward_can_limit_number_of_windows():
    plan = build_walk_forward_plan(
        make_development_set(make_dataset(50)),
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
        build_walk_forward_plan(
        make_development_set(make_dataset(30)), **kwargs)


def test_walk_forward_rejects_insufficient_dataset():
    with pytest.raises(SplitError, match="insuficiente"):
        build_walk_forward_plan(
        make_development_set(make_dataset(10)),
            train_bars=8,
            validation_bars=4,
            step_bars=2,
        )



def test_walk_forward_rejects_indices_outside_source_dataset_bounds():
    plan = build_walk_forward_plan(
        make_development_set(make_dataset(30)),
        train_bars=10,
        validation_bars=4,
        step_bars=4,
        max_windows=1,
    )
    original = plan.windows[0]
    forged = replace(
        original,
        train_start_index=original.train_start_index + 100,
        train_end_index=original.train_end_index + 100,
        validation_start_index=original.validation_start_index + 100,
        validation_end_index=original.validation_end_index + 100,
    )
    altered = replace(plan, windows=(forged,))

    with pytest.raises(SplitError, match="exceden el tamaño del dataset de origen"):
        validate_walk_forward_plan(altered)


def test_walk_forward_plan_records_source_dataset_bar_count():
    dataset = make_dataset(30)
    plan = build_walk_forward_plan(
        make_development_set(dataset),
        train_bars=10,
        validation_bars=4,
        step_bars=4,
    )

    assert plan.source_bar_count == len(make_development_set(dataset).dataset.bars)
    validate_walk_forward_plan(plan)



def test_walk_forward_binds_train_and_validation_bars_to_source_fingerprints():
    dataset = make_dataset(30)
    plan = build_walk_forward_plan(
        make_development_set(dataset),
        train_bars=10,
        validation_bars=4,
        step_bars=4,
        max_windows=1,
    )

    assert plan.source_bar_open_times == tuple(bar.open_time for bar in make_development_set(dataset).dataset.bars)
    assert plan.source_bar_sha256 == tuple(ohlcv_bar_sha256(bar) for bar in make_development_set(dataset).dataset.bars)
    validate_walk_forward_plan(plan)

    altered_fingerprints = list(plan.source_bar_sha256)
    altered_fingerprints[0] = "0" * 64
    altered = replace(plan, source_bar_sha256=tuple(altered_fingerprints))

    with pytest.raises(SplitError, match="no coincide con las barras de sus índices de origen"):
        validate_walk_forward_plan(altered)


def test_walk_forward_binds_excluded_timestamps_to_source_indices():
    plan = build_walk_forward_plan(
        make_development_set(make_dataset(30)),
        train_bars=10,
        validation_bars=4,
        step_bars=4,
        purge_bars=1,
        embargo_bars=1,
        max_windows=1,
    )
    altered_source_times = list(plan.source_bar_open_times)
    altered_source_times[10] = altered_source_times[10] + timedelta(seconds=30)
    altered = replace(plan, source_bar_open_times=tuple(altered_source_times))

    with pytest.raises(SplitError, match="no coinciden con sus índices en el dataset de origen"):
        validate_walk_forward_plan(altered)


def test_walk_forward_rejects_raw_dataset_and_holdout():
    from trading_engine.validation import split_dataset_chronologically

    source = make_dataset(40)
    split = split_dataset_chronologically(
        source,
        train_fraction=__import__("decimal").Decimal("0.6"),
        validation_fraction=__import__("decimal").Decimal("0.2"),
    )
    kwargs = dict(train_bars=8, validation_bars=4, step_bars=4)
    with pytest.raises(SplitError, match="requiere DevelopmentSet"):
        build_walk_forward_plan(source, **kwargs)
    with pytest.raises(SplitError, match="requiere DevelopmentSet"):
        build_walk_forward_plan(split.holdout, **kwargs)
