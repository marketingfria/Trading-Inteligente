from pathlib import Path
import sqlite3

import pytest

from trading_engine.android_persistence import (
    PENDING_RESTART, PERSISTENCE_PASS, check_android_persistence,
)


def _seed_security_stores(root: Path) -> None:
    with sqlite3.connect(root / "trusted-keys.sqlite3") as connection:
        connection.execute("""CREATE TABLE trusted_ed25519_keys (
            key_id TEXT PRIMARY KEY, public_key_b64 TEXT NOT NULL, status TEXT NOT NULL,
            created_at TEXT NOT NULL, revoked_at TEXT, revocation_reason TEXT)""")
        connection.execute(
            "INSERT INTO trusted_ed25519_keys VALUES (?, ?, 'active', ?, NULL, NULL)",
            ("stable-key", "cHVibGljLWtleQ==", "2026-01-01T00:00:00+00:00"),
        )
    with sqlite3.connect(root / "replay.sqlite3") as connection:
        connection.execute("""CREATE TABLE authenticated_source_receipts (
            manifest_id TEXT NOT NULL UNIQUE, ingestion_id TEXT NOT NULL UNIQUE,
            manifest_sha256 TEXT NOT NULL, dataset_sha256 TEXT NOT NULL,
            key_id TEXT NOT NULL, accepted_at TEXT NOT NULL)""")
        connection.execute(
            "INSERT INTO authenticated_source_receipts VALUES (?, ?, ?, ?, ?, ?)",
            ("stable-manifest", "stable-ingestion", "a" * 64, "b" * 64,
             "stable-key", "2026-01-01T00:00:00+00:00"),
        )


def test_android_persistence_requires_new_process_and_same_records(tmp_path: Path) -> None:
    data_dir = tmp_path / "app-files"
    root = data_dir / "trading-inteligente" / "compatibility"
    root.mkdir(parents=True)
    _seed_security_stores(root)
    assert check_android_persistence(data_dir, process_id="one") == PENDING_RESTART
    assert check_android_persistence(data_dir, process_id="one") == PENDING_RESTART
    assert check_android_persistence(data_dir, process_id="two") == PERSISTENCE_PASS


def test_android_persistence_rejects_changed_security_records(tmp_path: Path) -> None:
    data_dir = tmp_path / "app-files"
    root = data_dir / "trading-inteligente" / "compatibility"
    root.mkdir(parents=True)
    _seed_security_stores(root)
    assert check_android_persistence(data_dir, process_id="one") == PENDING_RESTART
    with sqlite3.connect(root / "trusted-keys.sqlite3") as connection:
        connection.execute("UPDATE trusted_ed25519_keys SET public_key_b64='Y2hhbmdlZA=='")
    with pytest.raises(RuntimeError, match="cambiaron"):
        check_android_persistence(data_dir, process_id="two")


def test_android_persistence_fails_closed_when_security_store_is_missing(tmp_path: Path) -> None:
    data_dir = tmp_path / "app-files"
    root = data_dir / "trading-inteligente" / "compatibility"
    root.mkdir(parents=True)
    (root / "trusted-keys.sqlite3").touch()
    (root / "replay.sqlite3").touch()
    with pytest.raises(RuntimeError, match="tabla persistida"):
        check_android_persistence(data_dir, process_id="one")
