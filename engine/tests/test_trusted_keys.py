from datetime import datetime, timedelta, timezone

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from trading_engine.source_manifest import (
    SourceManifestError,
    sign_source_dataset_manifest,
    verify_source_dataset_manifest,
)
from trading_engine.trusted_keys import SQLiteTrustedKeyStore, TrustedKeyStoreError
from test_validation import make_dataset


def test_trusted_key_store_persists_public_keys_and_verifies_manifest(tmp_path):
    database = tmp_path / "trust.sqlite3"
    private_key = Ed25519PrivateKey.generate()
    dataset = make_dataset(30)
    created = dataset.manifest.captured_at - timedelta(seconds=1)
    manifest = sign_source_dataset_manifest(
        dataset,
        manifest_id="manifest-trust-001",
        ingestion_id="ingestion-trust-001",
        market="SPOT",
        endpoint="/api/v3/klines",
        issued_at=dataset.manifest.captured_at + timedelta(seconds=1),
        key_id="ingestion-key-1",
        private_key=private_key,
    )

    SQLiteTrustedKeyStore(database).add_key(
        "ingestion-key-1", private_key.public_key(), created_at=created
    )
    active = SQLiteTrustedKeyStore(database).load_active_public_keys(
        as_of=manifest.issued_at
    )
    verify_source_dataset_manifest(
        manifest, dataset=dataset, trusted_public_keys=active
    )


def test_trusted_key_store_rejects_duplicate_unknown_and_reused_ids(tmp_path):
    store = SQLiteTrustedKeyStore(tmp_path / "trust.sqlite3")
    private_key = Ed25519PrivateKey.generate()
    store.add_key("key-1", private_key.public_key())

    with pytest.raises(TrustedKeyStoreError, match="ya existe"):
        store.add_key("key-1", Ed25519PrivateKey.generate().public_key())

    with pytest.raises(TrustedKeyStoreError, match="desconocida"):
        store.revoke_key("missing-key", reason="not registered")

    store.revoke_key("key-1", reason="scheduled key rotation")
    with pytest.raises(TrustedKeyStoreError, match="ya está revocada"):
        store.revoke_key("key-1", reason="duplicate revocation")
    with pytest.raises(TrustedKeyStoreError, match="ya existe"):
        store.add_key("key-1", Ed25519PrivateKey.generate().public_key())
    assert store.load_active_public_keys() == {}


def test_revoked_key_is_excluded_and_manifest_verification_fails_closed(tmp_path):
    store = SQLiteTrustedKeyStore(tmp_path / "trust.sqlite3")
    private_key = Ed25519PrivateKey.generate()
    dataset = make_dataset(30)
    now = dataset.manifest.captured_at + timedelta(seconds=2)
    manifest = sign_source_dataset_manifest(
        dataset,
        manifest_id="manifest-revoked-001",
        ingestion_id="ingestion-revoked-001",
        market="SPOT",
        endpoint="/api/v3/klines",
        issued_at=now,
        key_id="key-old",
        private_key=private_key,
    )
    store.add_key(
        "key-old", private_key.public_key(),
        created_at=dataset.manifest.captured_at - timedelta(seconds=1),
    )
    verify_source_dataset_manifest(
        manifest,
        dataset=dataset,
        trusted_public_keys=store.load_active_public_keys(as_of=now),
    )

    store.revoke_key("key-old", reason="key compromise", revoked_at=now)
    active = store.load_active_public_keys(as_of=now + timedelta(seconds=1))
    assert active == {}
    with pytest.raises(SourceManifestError, match="desconocido o no confiable"):
        verify_source_dataset_manifest(
            manifest, dataset=dataset, trusted_public_keys=active
        )


def test_key_rotation_keeps_new_key_and_removes_old_key(tmp_path):
    store = SQLiteTrustedKeyStore(tmp_path / "trust.sqlite3")
    old_key = Ed25519PrivateKey.generate()
    new_key = Ed25519PrivateKey.generate()
    now = datetime.now(timezone.utc)

    store.add_key("key-old", old_key.public_key(), created_at=now)
    store.add_key("key-new", new_key.public_key(), created_at=now)
    store.revoke_key(
        "key-old", reason="planned rotation",
        revoked_at=now + timedelta(seconds=1),
    )

    active = store.load_active_public_keys(as_of=now + timedelta(seconds=2))
    assert set(active) == {"key-new"}
    message = b"rotation-check"
    active["key-new"].verify(new_key.sign(message), message)
    with pytest.raises(InvalidSignature):
        active["key-new"].verify(old_key.sign(message), message)


def test_trusted_key_store_rejects_memory_database_and_invalid_timestamps(tmp_path):
    with pytest.raises(TrustedKeyStoreError, match="persistente"):
        SQLiteTrustedKeyStore(":memory:")

    store = SQLiteTrustedKeyStore(tmp_path / "trust.sqlite3")
    public_key = Ed25519PrivateKey.generate().public_key()
    with pytest.raises(TrustedKeyStoreError, match="zona horaria"):
        store.add_key("key-naive", public_key, created_at=datetime(2026, 1, 1))
    with pytest.raises(TrustedKeyStoreError, match="UTC"):
        store.load_active_public_keys(
            as_of=datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=1)))
        )
