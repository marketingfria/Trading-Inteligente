from io import BytesIO
from pathlib import Path

import pytest

from app.services.backup_storage import (
    BackupObjectAlreadyExistsError,
    BackupStorageError,
    BackupStorageTransientError,
    upload_encrypted_backup,
)
from app.services.backup_storage_r2 import CloudflareR2BackupStorageAdapter


class ProviderError(Exception):
    def __init__(self, code, status):
        self.response = {
            "Error": {"Code": code},
            "ResponseMetadata": {"HTTPStatusCode": status},
        }


class FakeS3:
    def __init__(self, *, existing=None, put_error=None, get_error=None):
        self.objects = dict(existing or {})
        self.put_error = put_error
        self.get_error = get_error
        self.put_calls = []
        self.get_calls = []

    def put_object(self, **kwargs):
        self.put_calls.append({k: v for k, v in kwargs.items() if k != "Body"})
        if self.put_error:
            raise self.put_error
        key = kwargs["Key"]
        if key in self.objects:
            raise ProviderError("PreconditionFailed", 412)
        self.objects[key] = kwargs["Body"].read()

    def get_object(self, **kwargs):
        self.get_calls.append(kwargs)
        if self.get_error:
            raise self.get_error
        return {"Body": BytesIO(self.objects[kwargs["Key"]])}


def make_backup(tmp_path: Path) -> Path:
    path = tmp_path / "encrypted.tar.age"
    path.write_bytes(b"opaque-encrypted-backup")
    return path


def adapter(client):
    return CloudflareR2BackupStorageAdapter(
        client, "ti-encrypted-backups", socket_timeout_seconds=12.0
    )


def test_r2_adapter_uses_atomic_create_only_put_and_verifies_download(tmp_path):
    source = make_backup(tmp_path)
    client = FakeS3()
    result = upload_encrypted_backup(
        source, "production/backup-001.tar.age", adapter(client),
        timeout_seconds=12.0,
    )
    assert result.size_bytes == source.stat().st_size
    assert client.put_calls[0]["IfNoneMatch"] == "*"
    assert client.put_calls[0]["Bucket"] == "ti-encrypted-backups"
    assert client.objects["production/backup-001.tar.age"] == source.read_bytes()
    assert len(client.get_calls) == 1


def test_r2_existing_identical_object_is_verified_without_overwrite(tmp_path):
    source = make_backup(tmp_path)
    key = "production/existing.tar.age"
    client = FakeS3(existing={key: source.read_bytes()})
    result = upload_encrypted_backup(source, key, adapter(client), timeout_seconds=12.0)
    assert result.sha256
    assert len(client.put_calls) == 1
    assert client.objects[key] == source.read_bytes()


def test_r2_existing_different_object_fails_closed(tmp_path):
    source = make_backup(tmp_path)
    key = "production/collision.tar.age"
    client = FakeS3(existing={key: b"different encrypted bytes"})
    with pytest.raises(Exception) as error:
        upload_encrypted_backup(source, key, adapter(client), timeout_seconds=12.0)
    from app.services.backup_storage import BackupIntegrityError
    assert isinstance(error.value, BackupIntegrityError)
    assert client.objects[key] == b"different encrypted bytes"


@pytest.mark.parametrize(
    ("provider_error", "expected"),
    [
        (ProviderError("PreconditionFailed", 412), BackupObjectAlreadyExistsError),
        (ProviderError("SlowDown", 503), BackupStorageTransientError),
        (ProviderError("AccessDenied", 403), BackupStorageError),
    ],
)
def test_r2_provider_errors_are_classified(provider_error, expected, tmp_path):
    client = FakeS3(put_error=provider_error)
    with pytest.raises(expected):
        adapter(client).put_file(make_backup(tmp_path), "production/x.tar.age", timeout_seconds=12.0)


def test_r2_rejects_timeout_mismatch_and_non_https_endpoint(tmp_path):
    client = FakeS3()
    with pytest.raises(ValueError):
        adapter(client).put_file(make_backup(tmp_path), "production/x.tar.age", timeout_seconds=30.0)
    from app.services.backup_storage_r2 import create_r2_s3_client
    invalid_endpoints = [
        "http://example.com",
        "https://attacker.example/path/0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com",
        "https://0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com.attacker.example",
        "https://user@0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com",
    ]
    for endpoint in invalid_endpoints:
        with pytest.raises(ValueError):
            create_r2_s3_client(
                endpoint_url=endpoint,
                access_key_id="not-a-real-key",
                secret_access_key="not-a-real-secret",
            )


def test_r2_download_refuses_to_overwrite_local_destination(tmp_path):
    client = FakeS3(existing={"production/x.tar.age": b"ciphertext"})
    destination = tmp_path / "already-there.tar.age"
    destination.write_bytes(b"keep-me")
    with pytest.raises(BackupStorageError):
        adapter(client).download_file(
            "production/x.tar.age", destination, timeout_seconds=12.0
        )
    assert destination.read_bytes() == b"keep-me"
