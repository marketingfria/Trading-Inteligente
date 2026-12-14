import os
import stat

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from app.main import create_app


def test_trusted_source_key_store_is_disabled_without_configuration():
    application = create_app(market_data_enabled=False)
    with TestClient(application) as client:
        response = client.get("/api/v1/source-provenance/status")

    assert response.status_code == 200
    assert response.json() == {
        "configured": False,
        "trust_store": "DISABLED",
        "active_trusted_keys": 0,
        "authenticated_ingestion_available": False,
        "authenticated_backtest_service_available": False,
    }


def test_trusted_source_key_store_is_initialized_from_absolute_path(tmp_path):
    database = tmp_path / "security" / "trusted.sqlite3"
    application = create_app(
        market_data_enabled=False,
        trusted_source_keys_database_path=database,
    )
    with TestClient(application) as client:
        response = client.get("/api/v1/source-provenance/status")

    assert response.status_code == 200
    assert response.json() == {
        "configured": True,
        "trust_store": "EMPTY",
        "active_trusted_keys": 0,
        "authenticated_ingestion_available": False,
        "authenticated_backtest_service_available": False,
    }
    assert database.exists()
    if os.name == "posix":
        assert stat.S_IMODE(database.stat().st_mode) == 0o600


def test_trusted_source_key_store_rejects_relative_path():
    with pytest.raises(ValueError, match="ruta absoluta"):
        create_app(
            market_data_enabled=False,
            trusted_source_keys_database_path="var/trusted.sqlite3",
        )


def test_trusted_source_key_store_reads_environment_configuration(tmp_path, monkeypatch):
    database = tmp_path / "env-trusted.sqlite3"
    monkeypatch.setenv("TRUSTED_SOURCE_KEYS_DB_PATH", str(database))
    application = create_app(market_data_enabled=False)

    with TestClient(application) as client:
        response = client.get("/api/v1/source-provenance/status")

    assert response.status_code == 200
    assert response.json()["configured"] is True
    assert database.exists()


def test_source_provenance_status_counts_active_keys_without_exposing_key_ids(tmp_path):
    from trading_engine.trusted_keys import SQLiteTrustedKeyStore

    database = tmp_path / "trusted.sqlite3"
    store = SQLiteTrustedKeyStore(database)
    store.add_key("private-internal-key-id", Ed25519PrivateKey.generate().public_key())
    application = create_app(
        market_data_enabled=False,
        trusted_source_keys_database_path=database,
    )

    with TestClient(application) as client:
        response = client.get("/api/v1/source-provenance/status")

    assert response.status_code == 200
    assert response.json() == {
        "configured": True,
        "trust_store": "READY",
        "active_trusted_keys": 1,
        "authenticated_ingestion_available": False,
        "authenticated_backtest_service_available": False,
    }
    assert "private-internal-key-id" not in response.text


def test_authenticated_backtest_service_requires_both_persistent_stores(tmp_path):
    from trading_engine.trusted_keys import SQLiteTrustedKeyStore

    trusted_database = tmp_path / "trusted.sqlite3"
    replay_database = tmp_path / "replay.sqlite3"
    SQLiteTrustedKeyStore(trusted_database).add_key(
        "active-test-key", Ed25519PrivateKey.generate().public_key()
    )
    application = create_app(
        market_data_enabled=False,
        trusted_source_keys_database_path=trusted_database,
        authenticated_backtest_replay_database_path=replay_database,
    )

    with TestClient(application) as client:
        response = client.get("/api/v1/source-provenance/status")

    assert response.status_code == 200
    assert response.json()["authenticated_ingestion_available"] is False
    assert response.json()["authenticated_backtest_service_available"] is True
    assert trusted_database.exists()
    assert replay_database.exists()
    assert application.state.authenticated_backtest_service is not None


def test_authenticated_backtest_service_is_disabled_without_replay_store(tmp_path):
    application = create_app(
        market_data_enabled=False,
        trusted_source_keys_database_path=tmp_path / "trusted.sqlite3",
    )

    with TestClient(application) as client:
        response = client.get("/api/v1/source-provenance/status")

    assert response.status_code == 200
    assert response.json()["authenticated_backtest_service_available"] is False
    assert application.state.authenticated_backtest_service is None


def test_authenticated_replay_store_rejects_relative_path():
    with pytest.raises(ValueError, match="ruta absoluta"):
        create_app(
            market_data_enabled=False,
            authenticated_backtest_replay_database_path="var/replay.sqlite3",
        )


def test_authenticated_backtest_service_rejects_shared_store_database_path(tmp_path):
    database = tmp_path / "shared.sqlite3"
    with pytest.raises(ValueError, match="archivos separados"):
        create_app(
            market_data_enabled=False,
            trusted_source_keys_database_path=database,
            authenticated_backtest_replay_database_path=database,
        )
