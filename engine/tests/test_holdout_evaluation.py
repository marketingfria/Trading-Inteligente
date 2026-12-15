from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import multiprocessing
import sqlite3

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from trading_engine.authenticated_walk_forward import build_authenticated_walk_forward_plan
from trading_engine.backtest import CostModel
from trading_engine.holdout_evaluation import (
    FrozenStrategyConfig,
    HoldoutAlreadyConsumed,
    HoldoutEvaluationError,
    HoldoutStoreError,
    SQLiteHoldoutEvaluationStore,
    evaluate_authenticated_holdout,
)
from trading_engine.source_manifest import sign_source_dataset_manifest
from trading_engine.selection_evidence import (
    SelectionCandidate,
    SelectionCriterion,
    SelectionRule,
    build_selection_evidence,
)
from trading_engine.selection_evidence_store import SQLiteSelectionEvidenceStore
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
    selection_store = SQLiteSelectionEvidenceStore(tmp_path / "selection.sqlite3")
    evidence = build_selection_evidence(
        authenticated.plan,
        development_split_sha256=authenticated.development_set.split_sha256,
        rule=SelectionRule(
            rule_id="test-max-median-return",
            version="1",
            criteria=(SelectionCriterion(metric="median_return", direction="MAX"),),
        ),
        candidates=(
            SelectionCandidate(
                candidate_id="baseline-no-signal-candidate",
                strategy_id="baseline-no-signal",
                implementation_version="1.0.0",
                parameters_json="{}",
                evaluation=development_run.evaluation,
            ),
        ),
    )
    selection_store.save(
        evidence,
        authenticated.plan,
        development_split_sha256=authenticated.development_set.split_sha256,
    )
    config = FrozenStrategyConfig(
        strategy_id="baseline-no-signal",
        implementation_version="1.0.0",
        parameters_json="{}",
        development_dataset_sha256=authenticated.development_set.dataset.manifest.content_sha256,
        development_split_sha256=authenticated.development_set.split_sha256,
        selection_evidence_sha256=evidence.evidence_sha256,
        development_evaluation_sha256=development_run.evaluation.evaluation_sha256,
    )
    return authenticated, key_store, config, development_run.evaluation, selection_store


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


def _evaluate(authenticated, key_store, config, development_evaluation, store, selection_store, strategy=None):
    return evaluate_authenticated_holdout(
        authenticated,
        strategy or FrozenNoSignal(config),
        config,
        development_evaluation,
        trusted_key_store=key_store,
        evaluation_store=store,
        selection_evidence_store=selection_store,
        starting_cash=Decimal("1000"),
        costs=CostModel(
            fee_bps_per_side=Decimal("0"),
            spread_bps=Decimal("0"),
            slippage_bps=Decimal("0"),
        ),
    )


def test_holdout_is_evaluated_once_and_only_summary_is_returned(tmp_path):
    authenticated, key_store, config, development_evaluation, selection_store = _setup(tmp_path)
    database = tmp_path / "holdout.sqlite3"
    store = SQLiteHoldoutEvaluationStore(database)

    report = _evaluate(authenticated, key_store, config, development_evaluation, store, selection_store)

    assert report.holdout_dataset_sha256 == authenticated.holdout_set.dataset.manifest.content_sha256
    assert report.source_manifest_sha256
    assert report.key_id == authenticated.source_manifest.key_id
    assert report.policy_sha256
    assert report.development_dataset_sha256 == config.development_dataset_sha256
    assert report.strategy_configuration_sha256 == config.configuration_sha256
    assert report.selection_evidence_sha256 == config.selection_evidence_sha256
    assert config.selection_evidence_sha256 != config.development_evaluation_sha256
    assert len(report.backtest_result_sha256) == 64
    assert report.sample_count == len(authenticated.holdout_set.dataset.bars)
    assert report.total_return == Decimal("0")
    assert report.fill_count == 0
    assert not hasattr(report, "bars")
    assert not hasattr(report, "equity_curve")
    receipt = store.receipt(report.holdout_dataset_sha256)
    assert receipt is not None and receipt[0] == report.report_sha256

    restarted = SQLiteHoldoutEvaluationStore(database)
    with pytest.raises(HoldoutAlreadyConsumed, match="ya fue consumido"):
        _evaluate(authenticated, key_store, config, development_evaluation, restarted, selection_store)


def test_holdout_rejects_strategy_that_can_fit(tmp_path):
    authenticated, key_store, config, development_evaluation, selection_store = _setup(tmp_path)
    store = SQLiteHoldoutEvaluationStore(tmp_path / "holdout.sqlite3")
    strategy = AdjustableStrategy(config)

    with pytest.raises(HoldoutEvaluationError, match="no admite estrategias"):
        _evaluate(authenticated, key_store, config, development_evaluation, store, selection_store, strategy)

    assert store.receipt(authenticated.holdout_set.dataset.manifest.content_sha256) is None


def test_holdout_rejects_configuration_not_bound_to_development(tmp_path):
    authenticated, key_store, config, development_evaluation, selection_store = _setup(tmp_path)
    store = SQLiteHoldoutEvaluationStore(tmp_path / "holdout.sqlite3")
    wrong = FrozenStrategyConfig(
        strategy_id=config.strategy_id,
        implementation_version=config.implementation_version,
        parameters_json=config.parameters_json,
        development_dataset_sha256="b" * 64,
        development_split_sha256=config.development_split_sha256,
        selection_evidence_sha256=config.selection_evidence_sha256,
        development_evaluation_sha256=config.development_evaluation_sha256,
    )
    strategy = FrozenNoSignal(wrong)

    with pytest.raises(HoldoutEvaluationError, match="candidato ganador"):
        _evaluate(authenticated, key_store, wrong, development_evaluation, store, selection_store, strategy)

    assert store.receipt(authenticated.holdout_set.dataset.manifest.content_sha256) is None


def test_holdout_claim_remains_consumed_if_strategy_fails_after_claim(tmp_path):
    authenticated, key_store, config, development_evaluation, selection_store = _setup(tmp_path)
    store = SQLiteHoldoutEvaluationStore(tmp_path / "holdout.sqlite3")

    class FailingFrozenStrategy(FrozenNoSignal):
        def generate_signal(self, bar, *, has_open_position):
            raise RuntimeError("deliberate test failure")

    with pytest.raises(HoldoutEvaluationError, match="después de consumir"):
        _evaluate(
            authenticated, key_store, config, development_evaluation, store, selection_store,
            FailingFrozenStrategy(config),
        )

    assert store.receipt(authenticated.holdout_set.dataset.manifest.content_sha256) == (None, None)
    with pytest.raises(HoldoutAlreadyConsumed):
        _evaluate(authenticated, key_store, config, development_evaluation, store, selection_store)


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
    authenticated, key_store, config, development_evaluation, selection_store = _setup(tmp_path)
    store = SQLiteHoldoutEvaluationStore(tmp_path / "holdout.sqlite3")

    class MismatchedStrategy(FrozenNoSignal):
        def __init__(self, frozen_config):
            super().__init__(frozen_config)
            self.implementation_version = "different-version"

    with pytest.raises(HoldoutEvaluationError, match="identidad y parámetros"):
        _evaluate(
            authenticated, key_store, config, development_evaluation, store, selection_store,
            MismatchedStrategy(config),
        )
    assert store.receipt(authenticated.holdout_set.dataset.manifest.content_sha256) is None


def test_holdout_rejects_walk_forward_evidence_modified_after_hashing(tmp_path):
    authenticated, key_store, config, development_evaluation, selection_store = _setup(tmp_path)
    store = SQLiteHoldoutEvaluationStore(tmp_path / "tampered-evidence.sqlite3")
    tampered = replace(
        development_evaluation,
        median_return=development_evaluation.median_return + Decimal("0.01"),
    )

    with pytest.raises(HoldoutEvaluationError, match="integridad"):
        _evaluate(authenticated, key_store, config, tampered, store, selection_store)

    assert store.receipt(authenticated.holdout_set.dataset.manifest.content_sha256) is None


def test_holdout_rejects_selection_evidence_from_another_evaluation(tmp_path):
    authenticated, key_store, config, development_evaluation, selection_store = _setup(tmp_path)
    store = SQLiteHoldoutEvaluationStore(tmp_path / "holdout.sqlite3")
    unrelated = FrozenStrategyConfig(
        strategy_id=config.strategy_id,
        implementation_version=config.implementation_version,
        parameters_json=config.parameters_json,
        development_dataset_sha256=config.development_dataset_sha256,
        development_split_sha256=config.development_split_sha256,
        selection_evidence_sha256=config.development_evaluation_sha256,
        development_evaluation_sha256=config.development_evaluation_sha256,
    )
    with pytest.raises(HoldoutEvaluationError, match="evidencia completa"):
        _evaluate(
            authenticated, key_store, unrelated, development_evaluation, store, selection_store,
            FrozenNoSignal(unrelated),
        )
    assert store.receipt(authenticated.holdout_set.dataset.manifest.content_sha256) is None



def test_holdout_rejects_strategy_that_is_not_the_selected_candidate(tmp_path):
    authenticated, key_store, config, development_evaluation, selection_store = _setup(tmp_path)
    store = SQLiteHoldoutEvaluationStore(tmp_path / "wrong-candidate.sqlite3")
    wrong = replace(config, strategy_id="different-strategy")
    with pytest.raises(HoldoutEvaluationError, match="candidato ganador"):
        _evaluate(
            authenticated, key_store, wrong, development_evaluation, store, selection_store,
            FrozenNoSignal(wrong),
        )
    assert store.receipt(authenticated.holdout_set.dataset.manifest.content_sha256) is None

def _claim_in_separate_process(database_path, barrier, result_queue, holdout_sha256):
    store = SQLiteHoldoutEvaluationStore(database_path)
    barrier.wait(timeout=10)
    try:
        store.claim(
            holdout_sha256=holdout_sha256,
            source_manifest_sha256="1" * 64,
            key_id="concurrent-key",
            manifest_id="concurrent-manifest",
            ingestion_id="concurrent-ingestion",
            development_dataset_sha256="2" * 64,
            development_split_sha256="3" * 64,
            strategy_configuration_sha256="4" * 64,
            selection_evidence_sha256="5" * 64,
            policy_sha256="6" * 64,
        )
        result_queue.put("claimed")
    except HoldoutAlreadyConsumed:
        result_queue.put("consumed")
    except Exception as exc:
        result_queue.put(f"error:{type(exc).__name__}:{exc}")


def test_two_processes_cannot_claim_the_same_holdout(tmp_path):
    database = tmp_path / "concurrent-holdout.sqlite3"
    store = SQLiteHoldoutEvaluationStore(database)
    holdout_sha256 = "a" * 64
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    result_queue = context.Queue()
    processes = [
        context.Process(
            target=_claim_in_separate_process,
            args=(str(database), barrier, result_queue, holdout_sha256),
        )
        for _ in range(2)
    ]
    for process in processes:
        process.start()
    results = [result_queue.get(timeout=20) for _ in processes]
    for process in processes:
        process.join(timeout=20)
        if process.is_alive():
            process.terminate()
            process.join()
            pytest.fail("El proceso de reclamación no terminó dentro del plazo.")
        assert process.exitcode == 0

    assert sorted(results) == ["claimed", "consumed"]
    assert store.receipt(holdout_sha256) == (None, None)


def test_holdout_remains_consumed_if_failure_occurs_before_claim(tmp_path):
    authenticated, key_store, config, development_evaluation, selection_store = _setup(tmp_path)
    store = SQLiteHoldoutEvaluationStore(tmp_path / "before-claim.sqlite3")

    class InvalidFrozenStrategy(FrozenNoSignal):
        def __init__(self, frozen_config):
            super().__init__(frozen_config)
            self.configuration_sha256 = "0" * 64

    with pytest.raises(HoldoutEvaluationError, match="huella de configuración"):
        _evaluate(
            authenticated, key_store, config, development_evaluation, store, selection_store,
            InvalidFrozenStrategy(config),
        )

    assert store.receipt(authenticated.holdout_set.dataset.manifest.content_sha256) is None


def test_holdout_stays_consumed_if_completion_fails_after_evaluation(tmp_path, monkeypatch):
    authenticated, key_store, config, development_evaluation, selection_store = _setup(tmp_path)
    store = SQLiteHoldoutEvaluationStore(tmp_path / "before-complete.sqlite3")

    def fail_complete(*, holdout_sha256, report_sha256):
        raise RuntimeError("simulated interruption before receipt completion")

    monkeypatch.setattr(store, "complete", fail_complete)
    with pytest.raises(RuntimeError, match="interruption"):
        _evaluate(authenticated, key_store, config, development_evaluation, store, selection_store)

    holdout_sha256 = authenticated.holdout_set.dataset.manifest.content_sha256
    assert store.receipt(holdout_sha256) == (None, None)
    with pytest.raises(HoldoutAlreadyConsumed):
        _evaluate(authenticated, key_store, config, development_evaluation, store, selection_store)


def test_holdout_store_fails_closed_on_corrupt_sqlite_file(tmp_path):
    database = tmp_path / "corrupt-holdout.sqlite3"
    database.write_bytes(b"not a sqlite database")
    with pytest.raises(HoldoutStoreError, match="inicializar"):
        SQLiteHoldoutEvaluationStore(database)



def test_holdout_receipt_rejects_inconsistent_completion_metadata(tmp_path):
    authenticated, key_store, config, development_evaluation, selection_store = _setup(tmp_path)
    database = tmp_path / "inconsistent-receipt.sqlite3"
    store = SQLiteHoldoutEvaluationStore(database)
    report = _evaluate(authenticated, key_store, config, development_evaluation, store, selection_store)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE holdout_evaluation_receipts
            SET completed_at = NULL
            WHERE holdout_sha256 = ?
            """,
            (report.holdout_dataset_sha256,),
        )

    with pytest.raises(HoldoutStoreError, match="campos de finalización inconsistentes"):
        store.receipt(report.holdout_dataset_sha256)
