import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pickle
import sqlite3
import subprocess
import sys

import pytest

from trading_engine import selection_evidence_store as store_module
from trading_engine.selection_evidence_store import (
    SQLiteSelectionEvidenceStore,
    SelectionEvidenceConflictError,
    SelectionEvidenceIntegrityError,
    SelectionEvidenceNotFoundError,
    SelectionEvidenceStoreError,
)

from test_selection_evidence import NoSignalStrategy, _candidate, _rule
from test_walk_forward_runner import make_plan
from trading_engine.selection_evidence import build_selection_evidence


def _evidence_and_plan():
    plan = make_plan()
    candidate = _candidate(plan, "alpha", "no-signal", NoSignalStrategy)
    evidence = build_selection_evidence(
        plan,
        development_split_sha256=plan.development_split_sha256,
        rule=_rule(),
        candidates=(candidate,),
    )
    return evidence, plan


def test_sqlite_selection_evidence_store_round_trip_and_presence(tmp_path):
    evidence, plan = _evidence_and_plan()
    store = SQLiteSelectionEvidenceStore(tmp_path / "selection-evidence.sqlite3")
    evidence_hash = store.save(evidence, plan, development_split_sha256=plan.development_split_sha256)
    restored = store.load(evidence_hash, plan, development_split_sha256=plan.development_split_sha256)
    assert evidence_hash == evidence.evidence_sha256
    assert restored == evidence
    assert store.exists(evidence_hash) is True
    assert store.exists("0" * 64) is False



def test_concurrent_store_initialization_of_empty_database_is_safe(tmp_path):
    database_path = tmp_path / "new-store.sqlite3"

    def initialize():
        return SQLiteSelectionEvidenceStore(database_path)

    with ThreadPoolExecutor(max_workers=2) as pool:
        stores = list(pool.map(lambda _: initialize(), range(2)))
    assert all(store.exists("0" * 64) is False for store in stores)


def test_save_is_idempotent_for_identical_canonical_document(tmp_path):
    evidence, plan = _evidence_and_plan()
    store = SQLiteSelectionEvidenceStore(tmp_path / "evidence.sqlite3")
    first = store.save(evidence, plan, development_split_sha256=plan.development_split_sha256)
    second = store.save(evidence, plan, development_split_sha256=plan.development_split_sha256)
    assert first == second == evidence.evidence_sha256


def test_concurrent_saves_of_same_evidence_are_serialized_and_idempotent(tmp_path):
    evidence, plan = _evidence_and_plan()
    store = SQLiteSelectionEvidenceStore(tmp_path / "evidence.sqlite3")

    def save_once():
        return store.save(evidence, plan, development_split_sha256=plan.development_split_sha256)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: save_once(), range(2)))
    assert results == [evidence.evidence_sha256, evidence.evidence_sha256]


def test_save_rejects_existing_identity_with_different_document(tmp_path):
    evidence, plan = _evidence_and_plan()
    path = tmp_path / "evidence.sqlite3"
    store = SQLiteSelectionEvidenceStore(path)
    store.save(evidence, plan, development_split_sha256=plan.development_split_sha256)

    connection = sqlite3.connect(path)
    connection.execute("DROP TRIGGER selection_evidence_no_update")
    connection.execute(
        "UPDATE selection_evidence SET document_json = document_json || ' ' WHERE evidence_sha256 = ?",
        (evidence.evidence_sha256,),
    )
    connection.commit()
    connection.close()

    with pytest.raises(SelectionEvidenceConflictError):
        store.save(evidence, plan, development_split_sha256=plan.development_split_sha256)


def test_load_rejects_document_byte_corruption(tmp_path):
    evidence, plan = _evidence_and_plan()
    path = tmp_path / "evidence.sqlite3"
    store = SQLiteSelectionEvidenceStore(path)
    store.save(evidence, plan, development_split_sha256=plan.development_split_sha256)

    connection = sqlite3.connect(path)
    connection.execute("DROP TRIGGER selection_evidence_no_update")
    connection.execute(
        "UPDATE selection_evidence SET document_json = document_json || ' ' WHERE evidence_sha256 = ?",
        (evidence.evidence_sha256,),
    )
    connection.commit()
    connection.close()

    with pytest.raises(SelectionEvidenceIntegrityError, match="SHA-256"):
        store.load(evidence.evidence_sha256, plan, development_split_sha256=plan.development_split_sha256)


def test_load_rejects_wrong_development_split(tmp_path):
    evidence, plan = _evidence_and_plan()
    store = SQLiteSelectionEvidenceStore(tmp_path / "evidence.sqlite3")
    store.save(evidence, plan, development_split_sha256=plan.development_split_sha256)
    with pytest.raises(SelectionEvidenceIntegrityError, match="validación"):
        store.load(evidence.evidence_sha256, plan, development_split_sha256="f" * 64)


def test_missing_evidence_has_specific_error(tmp_path):
    _, plan = _evidence_and_plan()
    store = SQLiteSelectionEvidenceStore(tmp_path / "evidence.sqlite3")
    with pytest.raises(SelectionEvidenceNotFoundError):
        store.load("a" * 64, plan, development_split_sha256=plan.development_split_sha256)


def test_store_rejects_utf8_byte_limit_even_when_character_count_is_lower(tmp_path, monkeypatch):
    evidence, plan = _evidence_and_plan()
    store = SQLiteSelectionEvidenceStore(tmp_path / "evidence.sqlite3")
    monkeypatch.setattr(store_module, "serialize_selection_evidence", lambda *args, **kwargs: "é" * 4_000_001)
    with pytest.raises(SelectionEvidenceStoreError, match="8 MB UTF-8"):
        store.save(evidence, plan, development_split_sha256=plan.development_split_sha256)


def test_store_schema_and_evidence_rows_are_immutable(tmp_path):
    evidence, plan = _evidence_and_plan()
    path = tmp_path / "evidence.sqlite3"
    store = SQLiteSelectionEvidenceStore(path)
    store.save(evidence, plan, development_split_sha256=plan.development_split_sha256)

    connection = sqlite3.connect(path)
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        connection.execute(
            "UPDATE selection_evidence SET document_json = 'changed' WHERE evidence_sha256 = ?",
            (evidence.evidence_sha256,),
        )
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        connection.execute(
            "DELETE FROM selection_evidence WHERE evidence_sha256 = ?",
            (evidence.evidence_sha256,),
        )
    connection.close()


def test_evidence_recovers_after_a_real_interpreter_restart(tmp_path):
    evidence, plan = _evidence_and_plan()
    database_path = tmp_path / "evidence.sqlite3"
    plan_path = tmp_path / "plan.pickle"
    store = SQLiteSelectionEvidenceStore(database_path)
    store.save(evidence, plan, development_split_sha256=plan.development_split_sha256)
    plan_path.write_bytes(pickle.dumps(plan))

    script = r"""
import pickle
import sys
from trading_engine.selection_evidence_store import SQLiteSelectionEvidenceStore
database, plan_file, evidence_hash, split_hash = sys.argv[1:]
with open(plan_file, "rb") as stream:
    plan = pickle.load(stream)
store = SQLiteSelectionEvidenceStore(database)
restored = store.load(evidence_hash, plan, development_split_sha256=split_hash)
assert restored.evidence_sha256 == evidence_hash
"""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
    completed = subprocess.run(
        [
            sys.executable, "-c", script, str(database_path), str(plan_path),
            evidence.evidence_sha256, plan.development_split_sha256,
        ],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr
