from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path


def _load_android_probe():
    repository_root = Path(__file__).resolve().parents[2]
    probe_path = (
        repository_root
        / "android"
        / "app"
        / "src"
        / "main"
        / "python"
        / "android_smoke.py"
    )
    spec = importlib.util.spec_from_file_location("android_smoke_under_test", probe_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("No se pudo cargar el probe Android para la prueba host.")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_android_probe_checks_contracts_orm_and_persisted_replay_across_processes(
    tmp_path: Path,
    monkeypatch,
) -> None:
    probe = _load_android_probe()

    monkeypatch.setattr(probe, "_PROCESS_ID", "android-probe-process-one")
    first = json.loads(probe.run_probe(str(tmp_path)))

    assert first["ok"] is True
    assert first["domain_contracts"] == "PASS"
    assert first["sqlalchemy_sqlite"] == "PASS"
    assert first["ed25519"] == "PASS"
    assert first["trusted_keys"] == "PASS"
    assert first["replay_protection"] == "PASS"
    assert first["persistence"] == "PENDING_RESTART"
    assert first["paper_database"] == "PASS"
    assert first["paper_database_process_persistence"] == "PENDING_RESTART"
    assert first["decimal_persistence"] == "PASS"
    assert first["selection_evidence_store"] == "PASS"
    app_wallet_db = tmp_path / "trading-inteligente" / "paper-wallet.sqlite3"
    assert app_wallet_db.is_file()
    assert not (tmp_path / "trading-inteligente" / "compatibility" / "paper-store.sqlite3").exists()
    evidence_db = tmp_path / "trading-inteligente" / "compatibility" / "selection-evidence.sqlite3"
    assert evidence_db.is_file()
    assert evidence_db != app_wallet_db
    with sqlite3.connect(evidence_db) as connection:
        assert connection.execute("SELECT COUNT(*) FROM selection_evidence").fetchone()[0] == 1
        first_evidence_hash = connection.execute(
            "SELECT evidence_sha256 FROM selection_evidence"
        ).fetchone()[0]

    monkeypatch.setattr(probe, "_PROCESS_ID", "android-probe-process-two")
    second = json.loads(probe.run_probe(str(tmp_path)))

    assert second["ok"] is True
    assert second["domain_contracts"] == "PASS"
    assert second["sqlalchemy_sqlite"] == "PASS"
    assert second["ed25519"] == "PASS"
    assert second["trusted_keys"] == "PASS"
    assert second["replay_protection"] == "PASS"
    assert second["persistence"] == "PASS"
    assert second["paper_database"] == "PASS"
    assert second["paper_database_process_persistence"] == "PASS"
    assert second["decimal_persistence"] == "PASS"
    assert second["selection_evidence_store"] == "PASS"
    with sqlite3.connect(evidence_db) as connection:
        assert connection.execute("SELECT COUNT(*) FROM selection_evidence").fetchone()[0] == 1
        assert connection.execute(
            "SELECT evidence_sha256 FROM selection_evidence"
        ).fetchone()[0] == first_evidence_hash
