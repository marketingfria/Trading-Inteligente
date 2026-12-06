from dataclasses import replace
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from trading_engine.source_manifest import (
    SourceManifestError,
    canonical_manifest_bytes,
    sign_source_dataset_manifest,
    verify_source_dataset_manifest,
)

from test_validation import make_dataset


def _signed(dataset=None, raw_payload=None):
    dataset = dataset or make_dataset(30)
    private_key = Ed25519PrivateKey.generate()
    manifest = sign_source_dataset_manifest(
        dataset,
        manifest_id="manifest-test-001",
        ingestion_id="ingestion-test-001",
        market="SPOT",
        endpoint="/api/v3/klines",
        issued_at=dataset.manifest.captured_at + timedelta(seconds=1),
        key_id="test-key-1",
        private_key=private_key,
        raw_payload=raw_payload,
    )
    return dataset, private_key, manifest


def test_signed_source_manifest_verifies_and_binds_exact_dataset():
    dataset, private_key, manifest = _signed()

    verify_source_dataset_manifest(
        manifest,
        dataset=dataset,
        trusted_public_keys={"test-key-1": private_key.public_key()},
    )

    assert manifest.normalized_sha256 == dataset.manifest.content_sha256
    assert manifest.bar_count == len(dataset.bars)
    assert canonical_manifest_bytes(manifest).startswith(
        b"TRADING-INTELIGENTE-SOURCE-MANIFEST-V1\x00"
    )


def test_source_manifest_rejects_unknown_trust_key():
    dataset, _, manifest = _signed()

    with pytest.raises(SourceManifestError, match="desconocido o no confiable"):
        verify_source_dataset_manifest(
            manifest,
            dataset=dataset,
            trusted_public_keys={},
        )


def test_source_manifest_rejects_modified_signed_field():
    dataset, private_key, manifest = _signed()
    modified = replace(manifest, market="FUTURES")

    with pytest.raises(SourceManifestError, match="firma"):
        verify_source_dataset_manifest(
            modified,
            dataset=dataset,
            trusted_public_keys={"test-key-1": private_key.public_key()},
        )


def test_source_manifest_rejects_a_different_dataset_even_with_valid_signature():
    dataset, private_key, manifest = _signed()

    with pytest.raises(SourceManifestError, match="no corresponde al dataset"):
        verify_source_dataset_manifest(
            manifest,
            dataset=make_dataset(31),
            trusted_public_keys={"test-key-1": private_key.public_key()},
        )



def test_source_manifest_verifies_raw_payload_hash_when_present():
    raw_payload = b'{"symbol":"BTCUSDT","bars":[]}'
    dataset, private_key, manifest = _signed(raw_payload=raw_payload)

    verify_source_dataset_manifest(
        manifest,
        dataset=dataset,
        trusted_public_keys={"test-key-1": private_key.public_key()},
        raw_payload=raw_payload,
    )


def test_source_manifest_rejects_raw_payload_hash_mismatch():
    raw_payload = b'{"symbol":"BTCUSDT","bars":[]}'
    dataset, private_key, manifest = _signed(raw_payload=raw_payload)

    with pytest.raises(SourceManifestError, match="payload bruto"):
        verify_source_dataset_manifest(
            manifest,
            dataset=dataset,
            trusted_public_keys={"test-key-1": private_key.public_key()},
            raw_payload=b'{"symbol":"ETHUSDT","bars":[]}',
        )


def test_source_manifest_accepts_precomputed_raw_page_digest():
    import hashlib

    digest = hashlib.sha256(b"framed-binance-pages").hexdigest()
    dataset, private_key, manifest = _signed_with_digest(digest)
    verify_source_dataset_manifest(
        manifest,
        dataset=dataset,
        trusted_public_keys={"test-key-1": private_key.public_key()},
        raw_payload_sha256=digest,
    )


def _signed_with_digest(digest):
    dataset = make_dataset(30)
    private_key = Ed25519PrivateKey.generate()
    manifest = sign_source_dataset_manifest(
        dataset,
        manifest_id="manifest-digest-001",
        ingestion_id="ingestion-digest-001",
        market="SPOT",
        endpoint="/api/v3/klines",
        issued_at=dataset.manifest.captured_at + timedelta(seconds=1),
        key_id="test-key-1",
        private_key=private_key,
        raw_payload_sha256=digest,
    )
    return dataset, private_key, manifest


def test_source_manifest_rejects_mismatched_precomputed_raw_digest():
    import hashlib

    digest = hashlib.sha256(b"framed-binance-pages").hexdigest()
    dataset, private_key, manifest = _signed_with_digest(digest)
    wrong_digest = hashlib.sha256(b"different-pages").hexdigest()
    with pytest.raises(SourceManifestError, match="payload bruto"):
        verify_source_dataset_manifest(
            manifest,
            dataset=dataset,
            trusted_public_keys={"test-key-1": private_key.public_key()},
            raw_payload_sha256=wrong_digest,
        )


def test_source_manifest_rejects_ambiguous_raw_payload_inputs():
    import hashlib

    raw = b"raw"
    digest = hashlib.sha256(raw).hexdigest()
    dataset = make_dataset(30)
    private_key = Ed25519PrivateKey.generate()
    with pytest.raises(SourceManifestError, match="no ambos"):
        sign_source_dataset_manifest(
            dataset,
            manifest_id="manifest-digest-002",
            ingestion_id="ingestion-digest-002",
            market="SPOT",
            endpoint="/api/v3/klines",
            issued_at=dataset.manifest.captured_at + timedelta(seconds=1),
            key_id="test-key-1",
            private_key=private_key,
            raw_payload=raw,
            raw_payload_sha256=digest,
        )
