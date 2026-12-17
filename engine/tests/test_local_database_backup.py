from __future__ import annotations

import hashlib
from decimal import Decimal
import sqlite3
from pathlib import Path
import zipfile

import pytest

from trading_engine.android_database import connect_local_database
from trading_engine.local_database_backup import (
    LocalBackupError,
    export_database_backup,
    restore_database_backup,
)


def _paths(root: Path) -> tuple[Path, Path]:
    private = root / "private"
    db = private / "trading-inteligente" / "paper-wallet.sqlite3"
    return private, db


def _make_db(private: Path, amount: str) -> Path:
    db = private / "trading-inteligente" / "paper-wallet.sqlite3"
    connection = connect_local_database(db)
    try:
        connection.execute(
            "INSERT INTO paper_portfolios(portfolio_id, currency) VALUES ('p1', 'USDT')"
        )
        connection.execute(
            """INSERT INTO paper_ledger_entries
               (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
               VALUES ('e1', 'p1', 'INITIAL_DEPOSIT', ?, 'USDT', 'initial', 'initial-1')""",
            (amount,),
        )
    finally:
        connection.close()
    return db


def _balance(db: Path) -> str:
    connection = sqlite3.connect(db)
    try:
        rows = connection.execute("SELECT amount FROM paper_ledger_entries ORDER BY rowid").fetchall()
        return str(sum((Decimal(row[0]) for row in rows), Decimal("0")))
    finally:
        connection.close()


def test_export_and_restore_preserve_full_sqlite_state_including_wal(tmp_path: Path) -> None:
    private, db = _paths(tmp_path)
    _make_db(private, "125.50")
    backup = tmp_path / "Documents" / "paper-backup.tibak"
    result = export_database_backup(private, backup)
    assert result["database_sha256"] == hashlib.sha256(
        zipfile.ZipFile(backup).read("database.sqlite3")
    ).hexdigest()
    assert backup.is_file()

    # Mutate the live DB after export; restoring must return to the backed-up image.
    connection = sqlite3.connect(db)
    try:
        connection.execute("INSERT INTO paper_ledger_entries (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key) VALUES ('e2', 'p1', 'DEPOSIT', '99.00', 'USDT', 'extra', 'deposit-2')")
        connection.commit()
    finally:
        connection.close()
    assert _balance(db) == "224.50"

    restored = restore_database_backup(private, backup)
    assert restored["status"] == "RESTORED"
    assert _balance(db) == "125.50"


def test_corrupt_backup_is_rejected_without_changing_live_database(tmp_path: Path) -> None:
    private, db = _paths(tmp_path)
    _make_db(private, "25.00")
    backup = tmp_path / "backup.tibak"
    export_database_backup(private, backup)
    damaged = tmp_path / "damaged.tibak"
    damaged.write_bytes(backup.read_bytes()[:-12] + b"corruption!!")
    with pytest.raises(LocalBackupError):
        restore_database_backup(private, damaged)
    assert _balance(db) == "25.00"


def test_restore_rejects_unexpected_archive_members(tmp_path: Path) -> None:
    private, db = _paths(tmp_path)
    _make_db(private, "12.00")
    malicious = tmp_path / "unexpected.tibak"
    with zipfile.ZipFile(malicious, "w") as archive:
        archive.writestr("../outside", "bad")
        archive.writestr("manifest.json", "{}")
    with pytest.raises(LocalBackupError):
        restore_database_backup(private, malicious)
    assert _balance(db) == "12.00"


def test_restore_rejects_schema_mismatch_before_replacing_database(tmp_path: Path) -> None:
    private, db = _paths(tmp_path)
    _make_db(private, "88.00")
    bad_db = tmp_path / "wrong.sqlite3"
    connection = sqlite3.connect(bad_db)
    connection.execute("PRAGMA user_version=1")
    connection.commit()
    connection.close()
    import json
    from trading_engine.local_database_backup import DATABASE_MEMBER, MANIFEST_MEMBER
    import trading_engine.local_database_backup as backup_module
    manifest = {
        "format": "trading-inteligente-sqlite-backup",
        "format_version": backup_module.BACKUP_FORMAT_VERSION,
        "created_at_utc": "2026-12-16T00:00:00Z",
        "schema_version": 1,
        "database_size": bad_db.stat().st_size,
        "database_sha256": hashlib.sha256(bad_db.read_bytes()).hexdigest(),
    }
    bad_archive = tmp_path / "wrong-schema.tibak"
    with zipfile.ZipFile(bad_archive, "w") as archive:
        archive.write(bad_db, DATABASE_MEMBER)
        archive.writestr(MANIFEST_MEMBER, json.dumps(manifest))
    with pytest.raises(LocalBackupError):
        restore_database_backup(private, bad_archive)
    assert _balance(db) == "88.00"


def test_first_launch_can_export_empty_current_schema(tmp_path: Path) -> None:
    private, db = _paths(tmp_path)
    backup = tmp_path / "empty.tibak"
    result = export_database_backup(private, backup)
    assert result["schema_version"] > 0
    assert backup.is_file()
    assert not db.exists()



def test_valid_backup_can_recover_a_corrupted_live_database(tmp_path: Path) -> None:
    private, db = _paths(tmp_path)
    _make_db(private, "45.00")
    backup = tmp_path / "good-backup.tibak"
    export_database_backup(private, backup)

    # Simulate a damaged main database. A valid external backup must still
    # be restorable; rollback preservation must not require a valid live DB.
    db.write_bytes(b"not a sqlite database")
    restored = restore_database_backup(private, backup)
    assert restored["status"] == "RESTORED"
    assert _balance(db) == "45.00"



def test_encrypted_backup_round_trip_and_wrong_password_is_non_destructive(tmp_path: Path) -> None:
    private, db = _paths(tmp_path)
    _make_db(private, "75.25")
    backup = tmp_path / "encrypted.tibak"
    result = export_database_backup(private, backup, password="correct horse battery staple")
    assert result["encrypted"] is True
    assert backup.read_bytes().startswith(b"TIBAKENC1")
    assert b"database.sqlite3" not in backup.read_bytes()

    connection = sqlite3.connect(db)
    try:
        connection.execute(
            "INSERT INTO paper_ledger_entries (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key) VALUES ('e2', 'p1', 'DEPOSIT', '10.00', 'USDT', 'extra', 'deposit-2')"
        )
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(LocalBackupError, match="contraseña incorrecta"):
        restore_database_backup(private, backup, password="wrong password value")
    assert _balance(db) == "85.25"

    restored = restore_database_backup(private, backup, password="correct horse battery staple")
    assert restored["status"] == "RESTORED"
    assert _balance(db) == "75.25"


def test_encrypted_backup_requires_password_and_detects_tampering(tmp_path: Path) -> None:
    private, db = _paths(tmp_path)
    _make_db(private, "18.00")
    backup = tmp_path / "encrypted.tibak"
    export_database_backup(private, backup, password="a sufficiently long password")
    with pytest.raises(LocalBackupError, match="introduce la contraseña"):
        restore_database_backup(private, backup)

    damaged = tmp_path / "tampered.tibak"
    raw = bytearray(backup.read_bytes())
    raw[-1] ^= 1
    damaged.write_bytes(raw)
    with pytest.raises(LocalBackupError, match="contraseña incorrecta"):
        restore_database_backup(private, damaged, password="a sufficiently long password")
    assert _balance(db) == "18.00"


def test_legacy_unencrypted_backup_remains_restorable(tmp_path: Path) -> None:
    private, db = _paths(tmp_path)
    _make_db(private, "32.00")
    backup = tmp_path / "legacy.tibak"
    export_database_backup(private, backup)
    connection = sqlite3.connect(db)
    try:
        connection.execute(
            "INSERT INTO paper_ledger_entries (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key) VALUES ('e2', 'p1', 'DEPOSIT', '5.00', 'USDT', 'extra', 'deposit-2')"
        )
        connection.commit()
    finally:
        connection.close()
    restored = restore_database_backup(private, backup)
    assert restored["status"] == "RESTORED"
    assert _balance(db) == "32.00"


def test_encrypted_backup_streams_without_reading_entire_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    private, db = _paths(tmp_path)
    _make_db(private, "64.00")
    backup = tmp_path / "streamed.tibak"
    password = "streaming backup password"

    def forbid_read_bytes(_self: Path) -> bytes:
        raise AssertionError("backup encryption/decryption must stream file contents")

    monkeypatch.setattr(Path, "read_bytes", forbid_read_bytes)
    result = export_database_backup(private, backup, password=password)
    assert result["encrypted"] is True

    restored = restore_database_backup(private, backup, password=password)
    assert restored["status"] == "RESTORED"
    assert _balance(db) == "64.00"



def test_streaming_envelope_is_compatible_with_previous_aesgcm_format(tmp_path: Path) -> None:
    import secrets

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    import trading_engine.local_database_backup as backup_module

    private, db = _paths(tmp_path)
    _make_db(private, "91.00")
    password = "compatibility test password"
    legacy_zip = tmp_path / "legacy-source.zip"
    export_database_backup(private, legacy_zip)

    # Recreate the previous one-shot AESGCM envelope exactly:
    # magic + salt + nonce + AESGCM.encrypt(nonce, zip_bytes, magic + salt).
    salt = secrets.token_bytes(backup_module.ENCRYPTED_SALT_BYTES)
    nonce = secrets.token_bytes(backup_module.ENCRYPTED_NONCE_BYTES)
    aad = backup_module.ENCRYPTED_MAGIC + salt
    key = backup_module._derive_backup_key(password, salt)
    old_ciphertext_and_tag = AESGCM(key).encrypt(nonce, legacy_zip.read_bytes(), aad)
    old_format_backup = tmp_path / "old-format.tibak"
    old_format_backup.write_bytes(aad + nonce + old_ciphertext_and_tag)

    # The new streaming decryptor must restore a backup produced by old code.
    connection = sqlite3.connect(db)
    try:
        connection.execute(
            "INSERT INTO paper_ledger_entries (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key) VALUES ('e2', 'p1', 'DEPOSIT', '9.00', 'USDT', 'extra', 'deposit-compat')"
        )
        connection.commit()
    finally:
        connection.close()
    restore_database_backup(private, old_format_backup, password=password)
    assert _balance(db) == "91.00"

    # Conversely, the previous one-shot reader must decrypt a new streamed file.
    streamed_backup = tmp_path / "new-streamed.tibak"
    export_database_backup(private, streamed_backup, password=password)
    raw = streamed_backup.read_bytes()
    header_size = (
        len(backup_module.ENCRYPTED_MAGIC)
        + backup_module.ENCRYPTED_SALT_BYTES
        + backup_module.ENCRYPTED_NONCE_BYTES
    )
    new_salt = raw[len(backup_module.ENCRYPTED_MAGIC):len(backup_module.ENCRYPTED_MAGIC) + backup_module.ENCRYPTED_SALT_BYTES]
    new_nonce = raw[len(backup_module.ENCRYPTED_MAGIC) + backup_module.ENCRYPTED_SALT_BYTES:header_size]
    new_aad = backup_module.ENCRYPTED_MAGIC + new_salt
    new_key = backup_module._derive_backup_key(password, new_salt)
    decrypted_zip = AESGCM(new_key).decrypt(new_nonce, raw[header_size:], new_aad)
    assert zipfile.ZipFile(__import__("io").BytesIO(decrypted_zip)).namelist() == [
        backup_module.DATABASE_MEMBER,
        backup_module.MANIFEST_MEMBER,
    ]



def test_failed_first_restore_removes_unvalidated_database_and_sidecars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import trading_engine.local_database_backup as backup_module

    source_private, _ = _paths(tmp_path / "source")
    _make_db(source_private, "17.00")
    backup = tmp_path / "valid.tibak"
    export_database_backup(source_private, backup)

    target_private, target_db = _paths(tmp_path / "fresh-install")

    def fail_final_validation(_database: Path):
        raise RuntimeError("simulated final database validation failure")

    monkeypatch.setattr(backup_module, "connect_local_database", fail_final_validation)
    with pytest.raises(LocalBackupError, match="No se pudo aplicar la copia"):
        restore_database_backup(target_private, backup)

    assert not target_db.exists()
    assert not Path(str(target_db) + "-wal").exists()
    assert not Path(str(target_db) + "-shm").exists()
