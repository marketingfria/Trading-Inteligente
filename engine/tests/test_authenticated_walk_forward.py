from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from trading_engine.authenticated_walk_forward import (
    AuthenticatedWalkForwardError,
    build_authenticated_walk_forward_plan,
    validate_authenticated_walk_forward_plan,
)
from trading_engine.source_manifest import sign_source_dataset_manifest
from trading_engine.backtest import MarketSignal, SignalAction

from test_validation import make_dataset


def _authenticated_plan():
    dataset = make_dataset(40)
    private_key = Ed25519PrivateKey.generate()
    manifest = sign_source_dataset_manifest(
        dataset,
        manifest_id="wf-manifest-001",
        ingestion_id="wf-ingestion-001",
        market="SPOT",
        endpoint="/api/v3/klines",
        issued_at=dataset.manifest.captured_at + timedelta(seconds=1),
        key_id="trusted-test-key",
        private_key=private_key,
    )
    keys = {"trusted-test-key": private_key.public_key()}
    authenticated = build_authenticated_walk_forward_plan(
        dataset,
        manifest,
        trusted_public_keys=keys,
        train_bars=12,
        validation_bars=5,
        step_bars=8,
        purge_bars=1,
        embargo_bars=2,
    )
    return authenticated, keys


def test_authenticated_walk_forward_plan_binds_manifest_dataset_and_windows():
    authenticated, keys = _authenticated_plan()

    validate_authenticated_walk_forward_plan(
        authenticated, trusted_public_keys=keys
    )

    assert authenticated.plan.source_dataset_sha256 == authenticated.development_set.dataset.manifest.content_sha256
    assert authenticated.plan.source_bar_count == len(authenticated.development_set.dataset.bars)
    assert authenticated.plan.reserved_holdout_sha256 == authenticated.development_set.holdout_dataset_sha256
    assert authenticated.holdout_set.dataset.manifest.content_sha256 == authenticated.plan.reserved_holdout_sha256
    assert authenticated.holdout_set.dataset.bars[0].open_time == authenticated.development_set.holdout_start
    assert authenticated.plan.source_bar_open_times[-1] < authenticated.development_set.holdout_start
    assert authenticated.development_set.dataset.bars[-1].close_time < authenticated.development_set.holdout_start
    assert authenticated.binding_sha256


def test_authenticated_walk_forward_rejects_untrusted_key():
    authenticated, _ = _authenticated_plan()

    with pytest.raises(AuthenticatedWalkForwardError, match="no confiable"):
        validate_authenticated_walk_forward_plan(
            authenticated, trusted_public_keys={}
        )


def test_authenticated_walk_forward_rejects_tampered_plan_binding():
    authenticated, keys = _authenticated_plan()
    altered = replace(authenticated, binding_sha256="0" * 64)

    with pytest.raises(AuthenticatedWalkForwardError, match="vinculación criptográfica"):
        validate_authenticated_walk_forward_plan(
            altered, trusted_public_keys=keys
        )


def test_authenticated_walk_forward_rejects_different_source_dataset():
    authenticated, keys = _authenticated_plan()
    altered = replace(
        authenticated,
        source_dataset=make_dataset(41),
    )

    with pytest.raises(AuthenticatedWalkForwardError, match="no corresponde al dataset"):
        validate_authenticated_walk_forward_plan(
            altered, trusted_public_keys=keys
        )



def test_sqlite_replay_store_persists_single_use_claim_across_instances(tmp_path):
    from trading_engine.replay_protection import (
        ReplayProtectionError,
        SQLiteReplayProtectionStore,
    )

    authenticated, _ = _authenticated_plan()
    database = tmp_path / "replay.sqlite3"
    first_store = SQLiteReplayProtectionStore(database)
    first_store.claim(
        authenticated.source_manifest,
        dataset_sha256=authenticated.source_dataset.manifest.content_sha256,
    )

    restarted_store = SQLiteReplayProtectionStore(database)
    with pytest.raises(ReplayProtectionError, match="ya fueron consumidos"):
        restarted_store.claim(
            authenticated.source_manifest,
            dataset_sha256=authenticated.source_dataset.manifest.content_sha256,
        )


def test_sqlite_replay_store_rejects_manifest_id_reuse_with_different_ingestion(tmp_path):
    from dataclasses import replace
    from trading_engine.replay_protection import (
        ReplayProtectionError,
        SQLiteReplayProtectionStore,
    )

    authenticated, _ = _authenticated_plan()
    store = SQLiteReplayProtectionStore(tmp_path / "replay.sqlite3")
    store.claim(
        authenticated.source_manifest,
        dataset_sha256=authenticated.source_dataset.manifest.content_sha256,
    )
    conflicting = replace(
        authenticated.source_manifest,
        ingestion_id="different-ingestion-001",
    )
    with pytest.raises(ReplayProtectionError, match="otra procedencia"):
        store.claim(
            conflicting,
            dataset_sha256=authenticated.source_dataset.manifest.content_sha256,
        )


def test_authenticated_runner_requires_and_consumes_persistent_replay_claim(tmp_path):
    from trading_engine.backtest import BacktestError, CostModel
    from trading_engine.replay_protection import SQLiteReplayProtectionStore
    from trading_engine.walk_forward_runner import run_authenticated_walk_forward_backtest

    authenticated, keys = _authenticated_plan()
    store = SQLiteReplayProtectionStore(tmp_path / "runner-replay.sqlite3")

    class FittedNoSignal:
        def generate_signal(self, bar, *, has_open_position):
            return None

    class NoSignalStrategy:
        def fit(self, training_data):
            return FittedNoSignal()

    options = dict(
        trusted_public_keys=keys,
        replay_protection_store=store,
        starting_cash=Decimal("1000"),
        costs=CostModel(
            fee_bps_per_side=Decimal("0"),
            spread_bps=Decimal("0"),
            slippage_bps=Decimal("0"),
        ),
        periods_per_year=525600,
        minimum_windows=1,
        minimum_observations=2,
        minimum_closed_trades=1,
        minimum_ratio_observations=2,
        minimum_ratio_trades=1,
    )
    run_authenticated_walk_forward_backtest(
        authenticated, NoSignalStrategy, **options
    )
    with pytest.raises(BacktestError, match="protección anti-replay"):
        run_authenticated_walk_forward_backtest(
            authenticated, NoSignalStrategy, **options
        )



def test_store_backed_builder_and_runner_recheck_revocation_before_backtest(tmp_path):
    from trading_engine.trusted_keys import SQLiteTrustedKeyStore
    from trading_engine.replay_protection import SQLiteReplayProtectionStore
    from trading_engine.authenticated_walk_forward import (
        build_authenticated_walk_forward_plan_from_store,
    )
    from trading_engine.backtest import BacktestError, CostModel
    from trading_engine.walk_forward_runner import (
        run_authenticated_walk_forward_backtest_from_store,
    )
    from test_validation import make_dataset

    dataset = make_dataset(40)
    private_key = Ed25519PrivateKey.generate()
    issued_at = dataset.manifest.captured_at + timedelta(seconds=1)
    manifest = sign_source_dataset_manifest(
        dataset,
        manifest_id="store-manifest-001",
        ingestion_id="store-ingestion-001",
        market="SPOT",
        endpoint="/api/v3/klines",
        issued_at=issued_at,
        key_id="store-key-1",
        private_key=private_key,
    )
    key_store = SQLiteTrustedKeyStore(tmp_path / "trusted.sqlite3")
    key_store.add_key(
        "store-key-1",
        private_key.public_key(),
        created_at=dataset.manifest.captured_at - timedelta(seconds=1),
    )
    authenticated = build_authenticated_walk_forward_plan_from_store(
        dataset,
        manifest,
        trusted_key_store=key_store,
        train_bars=12,
        validation_bars=5,
        step_bars=8,
        purge_bars=1,
        embargo_bars=2,
    )

    class FittedNoSignal:
        def generate_signal(self, bar, *, has_open_position):
            return None

    class NoSignalStrategy:
        def fit(self, training_data):
            return FittedNoSignal()

    key_store.revoke_key(
        "store-key-1",
        reason="test revocation",
        revoked_at=issued_at + timedelta(seconds=1),
    )
    replay_store = SQLiteReplayProtectionStore(tmp_path / "replay.sqlite3")
    with pytest.raises(BacktestError, match="procedencia de origen no autenticada"):
        run_authenticated_walk_forward_backtest_from_store(
            authenticated,
            NoSignalStrategy,
            trusted_key_store=key_store,
            replay_protection_store=replay_store,
            starting_cash=Decimal("1000"),
            costs=CostModel(
                fee_bps_per_side=Decimal("0"),
                spread_bps=Decimal("0"),
                slippage_bps=Decimal("0"),
            ),
            periods_per_year=525600,
            minimum_windows=1,
            minimum_observations=2,
            minimum_closed_trades=1,
            minimum_ratio_observations=2,
            minimum_ratio_trades=1,
        )

    # Failed trust validation must happen before consuming the replay receipt.
    # The failed trust check must not consume the manifest's one-time receipt.
    replay_store.claim(
        authenticated.source_manifest,
        dataset_sha256=dataset.manifest.content_sha256,
    )
    from trading_engine.replay_protection import ReplayProtectionError
    with pytest.raises(ReplayProtectionError, match="ya fueron consumidos"):
        replay_store.claim(
            authenticated.source_manifest,
            dataset_sha256=dataset.manifest.content_sha256,
        )


def test_store_backed_builder_rejects_unknown_key(tmp_path):
    from trading_engine.trusted_keys import SQLiteTrustedKeyStore
    from trading_engine.authenticated_walk_forward import (
        build_authenticated_walk_forward_plan_from_store,
    )
    from test_validation import make_dataset

    dataset = make_dataset(40)
    private_key = Ed25519PrivateKey.generate()
    manifest = sign_source_dataset_manifest(
        dataset,
        manifest_id="unknown-store-manifest",
        ingestion_id="unknown-store-ingestion",
        market="SPOT",
        endpoint="/api/v3/klines",
        issued_at=dataset.manifest.captured_at + timedelta(seconds=1),
        key_id="missing-store-key",
        private_key=private_key,
    )
    store = SQLiteTrustedKeyStore(tmp_path / "trusted.sqlite3")
    with pytest.raises(AuthenticatedWalkForwardError, match="no confiable"):
        build_authenticated_walk_forward_plan_from_store(
            dataset,
            manifest,
            trusted_key_store=store,
            train_bars=12,
            validation_bars=5,
            step_bars=8,
        )


def test_replay_store_restricts_database_file_permissions_on_posix(tmp_path):
    import os
    import stat
    from trading_engine.replay_protection import SQLiteReplayProtectionStore

    database = tmp_path / "replay.sqlite3"
    SQLiteReplayProtectionStore(database)

    assert database.exists()
    if os.name == "posix":
        assert stat.S_IMODE(database.stat().st_mode) == 0o600


@pytest.mark.parametrize("invalid_digest", ["g" * 64, "A" * 64, "f" * 63])
def test_sqlite_replay_store_rejects_malformed_dataset_digest(tmp_path, invalid_digest):
    from trading_engine.replay_protection import ReplayStoreError, SQLiteReplayProtectionStore

    authenticated, _ = _authenticated_plan()
    store = SQLiteReplayProtectionStore(tmp_path / "invalid-digest.sqlite3")

    with pytest.raises(ReplayStoreError, match="SHA-256 hexadecimal"):
        store.claim(authenticated.source_manifest, dataset_sha256=invalid_digest)


def test_authenticated_holdout_cannot_be_substituted_or_detached():
    authenticated, keys = _authenticated_plan()
    from dataclasses import replace
    forged_holdout = object.__new__(type(authenticated.holdout_set))
    for name in (
        "source_dataset_sha256", "development_dataset_sha256",
        "holdout_start", "split_sha256",
    ):
        object.__setattr__(forged_holdout, name, getattr(authenticated.holdout_set, name))
    object.__setattr__(forged_holdout, "dataset", make_dataset(5))
    altered = replace(authenticated, holdout_set=forged_holdout)
    with pytest.raises(AuthenticatedWalkForwardError, match="no corresponde exactamente"):
        validate_authenticated_walk_forward_plan(altered, trusted_public_keys=keys)
