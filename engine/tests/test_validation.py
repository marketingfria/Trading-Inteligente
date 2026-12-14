from datetime import timedelta
from decimal import Decimal

import pytest

from trading_engine.validation import SplitError, split_dataset_chronologically

from test_backtest import CAPTURED, START, bar
from trading_engine.ohlcv import OHLCVValidationError, validate_ohlcv_dataset


def make_dataset(count):
    return validate_ohlcv_dataset(
        [bar(index) for index in range(count)],
        requested_start=START,
        requested_end=START + timedelta(minutes=count + 1),
        captured_at=CAPTURED,
    )


def test_chronological_split_is_ordered_disjoint_and_audits_purged_bars():
    data = make_dataset(20)
    split = split_dataset_chronologically(
        data,
        train_fraction=Decimal("0.6"),
        validation_fraction=Decimal("0.2"),
        purge_bars=1,
        embargo_bars=1,
    )
    assert split.train.manifest.bar_count == 11
    assert split.validation.manifest.bar_count == 2
    assert split.test.manifest.bar_count == 3
    assert split.train.bars[-1].close_time < split.validation.bars[0].open_time
    assert split.validation.bars[-1].close_time < split.test.bars[0].open_time
    assert split.excluded_open_times == (
        bar(11).open_time,
        bar(12).open_time,
        bar(15).open_time,
        bar(16).open_time,
    )
    assert split.train.manifest.content_sha256 != split.validation.manifest.content_sha256
    assert split.validation.manifest.content_sha256 != split.test.manifest.content_sha256


def test_chronological_split_without_margins_preserves_all_bars():
    data = make_dataset(20)
    split = split_dataset_chronologically(
        data,
        train_fraction=Decimal("0.6"),
        validation_fraction=Decimal("0.2"),
    )
    assert split.train.manifest.bar_count == 12
    assert split.validation.manifest.bar_count == 4
    assert split.test.manifest.bar_count == 4
    assert not split.excluded_open_times


@pytest.mark.parametrize(
    "kwargs",
    [
        {"train_fraction": Decimal("0"), "validation_fraction": Decimal("0.2")},
        {"train_fraction": Decimal("0.7"), "validation_fraction": Decimal("0.3")},
        {"train_fraction": Decimal("NaN"), "validation_fraction": Decimal("0.2")},
        {"train_fraction": Decimal("0.6"), "validation_fraction": Decimal("0.2"), "purge_bars": -1},
        {"train_fraction": Decimal("0.6"), "validation_fraction": Decimal("0.2"), "embargo_bars": True},
    ],
)
def test_chronological_split_rejects_invalid_parameters(kwargs):
    with pytest.raises(SplitError):
        split_dataset_chronologically(make_dataset(20), **kwargs)


def test_chronological_split_rejects_samples_too_small_for_margins():
    with pytest.raises(SplitError, match="insuficiente"):
        split_dataset_chronologically(
            make_dataset(3),
            train_fraction=Decimal("0.5"),
            validation_fraction=Decimal("0.25"),
            purge_bars=1,
            embargo_bars=1,
        )


def make_development_set(dataset):
    return split_dataset_chronologically(
        dataset,
        train_fraction=Decimal("0.7"),
        validation_fraction=Decimal("0.2"),
    ).development


def test_split_emits_distinct_development_and_holdout_contracts():
    data = make_dataset(40)
    split = split_dataset_chronologically(
        data,
        train_fraction=Decimal("0.6"),
        validation_fraction=Decimal("0.2"),
    )
    assert split.development.dataset.bars[-1].close_time < split.holdout.dataset.bars[0].open_time
    assert split.development.dataset.manifest.content_sha256 == split.holdout.development_dataset_sha256
    assert split.holdout.dataset.manifest.content_sha256 == split.development.holdout_dataset_sha256
    assert split.development.source_dataset_sha256 == data.manifest.content_sha256
    assert split.holdout.source_dataset_sha256 == data.manifest.content_sha256
    assert split.development.split_sha256 == split.holdout.split_sha256


def test_development_and_holdout_contracts_cannot_be_constructed_directly():
    from trading_engine.validation import DevelopmentSet, HoldoutSet

    data = make_dataset(20)
    with pytest.raises(SplitError, match="solo puede proceder"):
        DevelopmentSet(data, "0" * 64, "1" * 64, START, Decimal("0.7"), Decimal("0.2"), 0, 0, "2" * 64)
    with pytest.raises(SplitError, match="solo puede proceder"):
        HoldoutSet(data, "0" * 64, "1" * 64, START, "2" * 64)
