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

    assert authenticated.plan.source_dataset_sha256 == authenticated.source_dataset.manifest.content_sha256
    assert authenticated.plan.source_bar_count == len(authenticated.source_dataset.bars)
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
