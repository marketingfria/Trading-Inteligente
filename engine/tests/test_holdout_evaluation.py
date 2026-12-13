from datetime import timedelta
from decimal import Decimal

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from trading_engine.authenticated_walk_forward import build_authenticated_walk_forward_plan
from trading_engine.backtest import CostModel
from trading_engine.holdout_evaluation import (
    FrozenStrategyConfig,
    HoldoutAlreadyConsumed,
    HoldoutEvaluationError,
    SQLiteHoldoutEvaluationStore,
    evaluate_authenticated_holdout,
)
from trading_engine.source_manifest import sign_source_dataset_manifest
from trading_engine.trusted_keys import SQLiteTrustedKeyStore
from trading_engine.walk_forward_runner import run_walk_forward_backtest

from test_validation import make_dataset


def _setup(tmp_path):
    dataset = make_dataset(40)
    private_key = Ed25519PrivateKey.generate()
    issued_at = dataset.manifest.captured_at + timedelta(seconds=1)
    manifest = sign_source_dataset_manifest(
        dataset,
        manifest_id="holdout-manifest-001",
        ingestion_id="holdout-ingestion-001",
        market="SPOT",
        endpoint="/api/v3/klines",
        issued_at=issued_at,
        key_id="holdout-key-1",
        private_key=private_key,
    )
    key_store = SQLiteTrustedKeyStore(tmp_path / "trusted.sqlite3")
    key_store.add_key(
        "holdout-key-1",
        private_key.public_key(),
        created_at=dataset.manifest.captured_at - timedelta(seconds=1),
    )
    authenticated = build_authenticated_walk_forward_plan(
        dataset,
        manifest,
        trusted_public_keys={"holdout-key-1": private_key.public_key()},
        train_bars=8,
        validation_bars=3,
        step_bars=3,
    )
    class FittedNoSignal:
        def generate_signal(self, bar, *, has_open_position):
            return None

    class NoSignalStrategy:
        def fit(self, training_data):
            return FittedNoSignal()

    development_run = run_walk_forward_backtest(
        authenticated.plan,
        NoSignalStrategy,
        starting_cash=Decimal("1000"),
        costs=CostModel(
            fee_bps_per_side=Decimal("0"),
            spread_bps=Decimal("0"),
            slippage_bps=Decimal("0"),
        ),
        periods_per_year=525600,
        minimum_windows=3,
        minimum_observations=2,
        minimum_ratio_observations=2,
    )
    config = FrozenStrategyConfig(
        strategy_id="baseline-no-signal",
        implementation_version="1.0.0",
        parameters_json="{}",
        development_dataset_sha256=authenticated.development_set.dataset.manifest.content_sha256,
        development_split_sha256=authenticated.development_set.split_sha256,
        selection_evidence_sha256=development_run.evaluation.evaluation_sha256,
    )
    return authenticated, key_store, config, development_run.evaluation


class FrozenNoSignal:
    def __init__(self, config):
        self.strategy_id = config.strategy_id
        self.implementation_version = config.implementation_version
        self.parameters_json = config.parameters_json
        self.configuration_sha256 = config.configuration_sha256

    def generate_signal(self, bar, *, has_open_position):
        return None


class AdjustableStrategy(FrozenNoSignal):
    def fit(self, training_data):
        raise AssertionError("El holdout nunca debe llamar fit().")


def _evaluate(authenticated, key_store, config, development_evaluation, store, strategy=None):
    return evaluate_authenticated_holdout(
        authenticated,
        strategy or FrozenNoSignal(config),
        config,
        development_evaluation,
        trusted_key_store=key_store,
        evaluation_store=store,
        starting_cash=Decimal("1000"),
        costs=CostModel(
            fee_bps_per_side=Decimal("0"),
            spread_bps=Decimal("0"),
            slippage_bps=Decimal("0"),
        ),
    )


def test_holdout_is_evaluated_once_and_only_summary_is_returned(tmp_path):
    authenticated, key_store, config, development_evaluation = _setup(tmp_path)
    database = tmp_path / "holdout.sqlite3"
    store = SQLiteHoldoutEvaluationStore(database)

    report = _evaluate(authenticated, key_store, config, development_evaluation, store)

    assert report.holdout_dataset_sha256 == authenticated.holdout_set.dataset.manifest.content_sha256
    assert report.source_manifest_sha256
    assert report.key_id == authenticated.source_manifest.key_id
    assert report.policy_sha256
    assert report.development_dataset_sha256 == config.development_dataset_sha256
    assert report.strategy_configuration_sha256 == config.configuration_sha256
    assert report.selection_evidence_sha256 == config.selection_evidence_sha256
    assert report.sample_count == len(authenticated.holdout_set.dataset.bars)
    assert report.total_return == Decimal("0")
    assert report.fill_count == 0
    assert not hasattr(report, "bars")
    assert not hasattr(report, "equity_curve")
    receipt = store.receipt(report.holdout_dataset_sha256)
    assert receipt is not None and receipt[0] == report.report_sha256

    restarted = SQLiteHoldoutEvaluationStore(database)
    with pytest.raises(HoldoutAlreadyConsumed, match="ya fue consumido"):
        _evaluate(authenticated, key_store, config, development_evaluation, restarted)


def test_holdout_rejects_strategy_that_can_fit(tmp_path):
    authenticated, key_store, config, development_evaluation = _setup(tmp_path)
    store = SQLiteHoldoutEvaluationStore(tmp_path / "holdout.sqlite3")
    strategy = AdjustableStrategy(config.configuration_sha256)

    with pytest.raises(HoldoutEvaluationError, match="no admite estrategias"):
        _evaluate(authenticated, key_store, config, development_evaluation, store, strategy)

    assert store.receipt(authenticated.holdout_set.dataset.manifest.content_sha256) is None


def test_holdout_rejects_configuration_not_bound_to_development(tmp_path):
    authenticated, key_store, config, development_evaluation = _setup(tmp_path)
    store = SQLiteHoldoutEvaluationStore(tmp_path / "holdout.sqlite3")
    wrong = FrozenStrategyConfig(
        strategy_id=config.strategy_id,
        implementation_version=config.implementation_version,
        parameters_json=config.parameters_json,
        development_dataset_sha256="b" * 64,
        development_split_sha256=config.development_split_sha256,
        selection_evidence_sha256=config.selection_evidence_sha256,
    )
    strategy = FrozenNoSignal(wrong)

    with pytest.raises(HoldoutEvaluationError, match="walk-forward válida"):
        _evaluate(authenticated, key_store, wrong, development_evaluation, store, strategy)

    assert store.receipt(authenticated.holdout_set.dataset.manifest.content_sha256) is None


def test_holdout_claim_remains_consumed_if_strategy_fails_after_claim(tmp_path):
    authenticated, key_store, config, development_evaluation = _setup(tmp_path)
    store = SQLiteHoldoutEvaluationStore(tmp_path / "holdout.sqlite3")

    class FailingFrozenStrategy(FrozenNoSignal):
        def generate_signal(self, bar, *, has_open_position):
            raise RuntimeError("deliberate test failure")

    with pytest.raises(HoldoutEvaluationError, match="después de consumir"):
        _evaluate(
            authenticated, key_store, config, development_evaluation, store,
            FailingFrozenStrategy(config),
        )

    assert store.receipt(authenticated.holdout_set.dataset.manifest.content_sha256) == (None, None)
    with pytest.raises(HoldoutAlreadyConsumed):
        _evaluate(authenticated, key_store, config, development_evaluation, store)


def test_holdout_store_rejects_memory_database_and_bad_hash(tmp_path):
    with pytest.raises(ValueError, match="persistente"):
        SQLiteHoldoutEvaluationStore(":memory:")
    store = SQLiteHoldoutEvaluationStore(tmp_path / "holdout.sqlite3")
    with pytest.raises(Exception, match="SHA-256"):
        store.claim(
            holdout_sha256="bad",
            source_manifest_sha256="f" * 64,
            key_id="key",
            manifest_id="m",
            ingestion_id="i",
            development_dataset_sha256="a" * 64,
            development_split_sha256="b" * 64,
            strategy_configuration_sha256="c" * 64,
            selection_evidence_sha256="d" * 64,
            policy_sha256="e" * 64,
        )


def test_holdout_rejects_strategy_identity_mismatch_before_claim(tmp_path):
    authenticated, key_store, config, development_evaluation = _setup(tmp_path)
    store = SQLiteHoldoutEvaluationStore(tmp_path / "holdout.sqlite3")

    class MismatchedStrategy(FrozenNoSignal):
        def __init__(self, frozen_config):
            super().__init__(frozen_config)
            self.implementation_version = "different-version"

    with pytest.raises(HoldoutEvaluationError, match="identidad y parámetros"):
        _evaluate(
            authenticated, key_store, config, development_evaluation, store,
            MismatchedStrategy(config),
        )
    assert store.receipt(authenticated.holdout_set.dataset.manifest.content_sha256) is None


def test_holdout_rejects_selection_evidence_from_another_evaluation(tmp_path):
    authenticated, key_store, config, development_evaluation = _setup(tmp_path)
    store = SQLiteHoldoutEvaluationStore(tmp_path / "holdout.sqlite3")
    unrelated = FrozenStrategyConfig(
        strategy_id=config.strategy_id,
        implementation_version=config.implementation_version,
        parameters_json=config.parameters_json,
        development_dataset_sha256=config.development_dataset_sha256,
        development_split_sha256=config.development_split_sha256,
        selection_evidence_sha256="b" * 64,
    )
    with pytest.raises(HoldoutEvaluationError, match="walk-forward válida"):
        _evaluate(
            authenticated, key_store, unrelated, development_evaluation, store,
            FrozenNoSignal(unrelated),
        )
    assert store.receipt(authenticated.holdout_set.dataset.manifest.content_sha256) is None
