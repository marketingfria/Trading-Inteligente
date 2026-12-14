from pathlib import Path

import pytest

from app.services.backup_storage import (
    BackupIntegrityError,
    BackupObjectAlreadyExistsError,
    BackupStorageTransientError,
    upload_encrypted_backup,
)


class FakeStorage:
    def __init__(self, *, failures=0, corrupt_download=False, existing=False, preexisting=None):
        self.failures = failures
        self.corrupt_download = corrupt_download
        self.existing = existing
        self.objects = dict(preexisting or {})
        self.put_calls = 0

    def put_file(self, source, object_key, *, timeout_seconds):
        self.put_calls += 1
        assert timeout_seconds > 0
        if self.existing and object_key not in self.objects:
            self.objects[object_key] = b"conflicting-existing-object"
            raise BackupObjectAlreadyExistsError("already exists")
        if object_key in self.objects:
            raise BackupObjectAlreadyExistsError("already exists")
        if self.failures:
            self.failures -= 1
            raise BackupStorageTransientError("temporary failure")
        self.objects[object_key] = source.read_bytes()

    def download_file(self, object_key, destination, *, timeout_seconds):
        assert timeout_seconds > 0
        data = self.objects[object_key]
        if self.corrupt_download:
            data += b"corrupt"
        destination.write_bytes(data)


def make_backup(tmp_path: Path) -> Path:
    path = tmp_path / "backup-test.tar.age"
    path.write_bytes(b"encrypted-test-payload")
    return path


def test_uploads_only_encrypted_archive_and_verifies_remote_hash(tmp_path):
    source = make_backup(tmp_path)
    storage = FakeStorage()
    result = upload_encrypted_backup(source, "trading/backup-001.tar.age", storage)
    assert result.object_key == "trading/backup-001.tar.age"
    assert result.size_bytes == source.stat().st_size
    assert len(result.sha256) == 64
    assert result.upload_attempts == 1
    assert storage.objects[result.object_key] == source.read_bytes()
    assert source.exists()


def test_retries_only_transient_upload_failures(tmp_path):
    storage = FakeStorage(failures=2)
    result = upload_encrypted_backup(
        make_backup(tmp_path), "trading/retry.tar.age", storage,
        retry_delay_seconds=0, sleeper=lambda _: None,
    )
    assert result.upload_attempts == 3
    assert storage.put_calls == 3


def test_transient_failure_stops_after_bounded_attempts(tmp_path):
    storage = FakeStorage(failures=10)
    with pytest.raises(BackupStorageTransientError):
        upload_encrypted_backup(
            make_backup(tmp_path), "trading/fail.tar.age", storage,
            max_attempts=2, retry_delay_seconds=0, sleeper=lambda _: None,
        )
    assert storage.put_calls == 2


def test_identical_existing_object_is_accepted_without_overwrite(tmp_path):
    source = make_backup(tmp_path)
    key = "trading/existing.tar.age"
    storage = FakeStorage(preexisting={key: source.read_bytes()})
    result = upload_encrypted_backup(source, key, storage)
    assert result.sha256
    assert storage.put_calls == 1
    assert storage.objects[key] == source.read_bytes()


def test_different_existing_object_is_rejected_without_overwrite(tmp_path):
    key = "trading/conflict.tar.age"
    storage = FakeStorage(existing=True)
    with pytest.raises(BackupIntegrityError):
        upload_encrypted_backup(make_backup(tmp_path), key, storage)
    assert storage.put_calls == 1
    assert storage.objects[key] == b"conflicting-existing-object"


def test_downloaded_checksum_mismatch_fails_closed(tmp_path):
    storage = FakeStorage(corrupt_download=True)
    with pytest.raises(BackupIntegrityError):
        upload_encrypted_backup(make_backup(tmp_path), "trading/corrupt.tar.age", storage)


@pytest.mark.parametrize("filename", ["backup.tar", "backup.age", "backup.zip", "backup.tar.age.txt"])
def test_rejects_non_age_archive_names(tmp_path, filename):
    source = tmp_path / filename
    source.write_bytes(b"not-an-encrypted-archive")
    with pytest.raises(ValueError):
        upload_encrypted_backup(source, "trading/rejected.tar.age", FakeStorage())


def test_rejects_empty_archive_and_unsafe_object_key(tmp_path):
    source = tmp_path / "empty.tar.age"
    source.write_bytes(b"")
    with pytest.raises(ValueError):
        upload_encrypted_backup(source, "trading/empty.tar.age", FakeStorage())
    source.write_bytes(b"encrypted")
    for unsafe_key in ("../outside.tar.age", "trading//empty.tar.age", "trading/./dot.tar.age"):
        with pytest.raises(ValueError):
            upload_encrypted_backup(source, unsafe_key, FakeStorage())


def test_rejects_symlink_source(tmp_path):
    source = make_backup(tmp_path)
    link = tmp_path / "linked.tar.age"
    link.symlink_to(source)
    with pytest.raises(ValueError):
        upload_encrypted_backup(link, "trading/link.tar.age", FakeStorage())
