from datetime import datetime, timedelta, timezone
from pathlib import Path
import base64

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from trading_engine.android_persistence import (
    PENDING_RESTART,
    PERSISTENCE_PASS,
    check_android_persistence,
)
from trading_engine.replay_protection import SQLiteReplayProtectionStore
from trading_engine.source_manifest import SourceDatasetManifest, canonical_manifest_bytes
from trading_engine.trusted_keys import SQLiteTrustedKeyStore


def _seed_security_stores(root: Path) -> None:
    private_key = Ed25519PrivateKey.generate()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    key_id = "android-persistence-test-key"
    unsigned = SourceDatasetManifest(
        manifest_version=1,
        manifest_id="android-persistence-test-manifest",
        ingestion_id="android-persistence-test-ingestion",
        source="ANDROID_PERSISTENCE_TEST",
        market="SPOT",
        endpoint="LOCAL_TEST",
        symbol="BTCUSDT",
        interval="1m",
        requested_start=now - timedelta(minutes=2),
        requested_end=now - timedelta(minutes=1),
        captured_at=now,
        issued_at=now + timedelta(seconds=1),
        bar_count=1,
        first_open_time=now - timedelta(minutes=2),
        last_open_time=now - timedelta(minutes=2),
        gaps=(),
        normalized_sha256="a" * 64,
        raw_payload_sha256=None,
        normalizer_version="test-1",
        key_id=key_id,
        signature_b64="pending",
    )
    signature = private_key.sign(canonical_manifest_bytes(unsigned))
    manifest = SourceDatasetManifest(
        **{
            field: getattr(unsigned, field)
            for field in unsigned.__dataclass_fields__
            if field != "signature_b64"
        },
        signature_b64=base64.b64encode(signature).decode("ascii"),
    )
    SQLiteTrustedKeyStore(root / "trusted-keys.sqlite3").add_key(
        key_id, private_key.public_key(), created_at=now
    )
    SQLiteReplayProtectionStore(root / "replay.sqlite3").claim(
        manifest, dataset_sha256="b" * 64
    )


def test_android_persistence_requires_a_new_process_and_retains_security_records(tmp_path: Path) -> None:
    data_dir = tmp_path / "app-files"
    compatibility_dir = data_dir / "trading-inteligente" / "compatibility"
    compatibility_dir.mkdir(parents=True)
    _seed_security_stores(compatibility_dir)

    assert check_android_persistence(data_dir, process_id="process-one") == PENDING_RESTART
    assert check_android_persistence(data_dir, process_id="process-one") == PENDING_RESTART
    assert check_android_persistence(data_dir, process_id="process-two") == PERSISTENCE_PASS


def test_android_persistence_fails_closed_when_security_store_is_missing(tmp_path: Path) -> None:
    data_dir = tmp_path / "app-files"
    compatibility_dir = data_dir / "trading-inteligente" / "compatibility"
    compatibility_dir.mkdir(parents=True)
    (compatibility_dir / "trusted-keys.sqlite3").touch()
    (compatibility_dir / "replay.sqlite3").touch()

    import pytest

    with pytest.raises(RuntimeError, match="registros persistidos"):
        check_android_persistence(data_dir, process_id="process-one")
