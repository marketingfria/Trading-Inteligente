from decimal import Decimal
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from trading_engine.local_store import SQLitePaperStore
from trading_engine.local_task_store import (
    LocalTaskConflictError,
    LocalTaskStateError,
    SQLiteLocalTaskStore,
)


def _setup(tmp_path):
    path = tmp_path / "paper.sqlite3"
    SQLitePaperStore(path).create_portfolio("1000")
    return path, SQLiteLocalTaskStore(path)


def test_task_is_persisted_without_execution_authorization_or_economic_side_effects(tmp_path):
    path, store = _setup(tmp_path)
    task = store.create_task("TECHNICAL_ANALYSIS", idempotency_key="analysis-task-0001")

    assert task.status == "PENDING"
    assert task.execution_authorized is False
    assert task.attempt_count == 0
    with sqlite3.connect(path) as connection:
        assert connection.execute(
            "SELECT execution_authorized FROM paper_local_tasks WHERE task_id=?",
            (task.task_id,),
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM paper_local_task_events WHERE task_id=?",
            (task.task_id,),
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM paper_ledger_entries"
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='paper_fills'"
        ).fetchone()[0] == 0


def test_task_creation_is_idempotent_and_rejects_different_task_type(tmp_path):
    _path, store = _setup(tmp_path)
    first = store.create_task("OHLCV_DOWNLOAD", idempotency_key="task-create-0001")
    replay = store.create_task("OHLCV_DOWNLOAD", idempotency_key="task-create-0001")
    assert replay.task_id == first.task_id

    with pytest.raises(LocalTaskConflictError):
        store.create_task("MARKET_SCAN", idempotency_key="task-create-0001")


def test_running_task_is_marked_interrupted_after_store_reopen(tmp_path):
    path, store = _setup(tmp_path)
    created = store.create_task("MARKET_SCAN", idempotency_key="market-scan-0001")
    running = store.start_task(created.task_id)
    assert running.status == "RUNNING"
    assert running.attempt_count == 1

    reopened = SQLiteLocalTaskStore(path)
    recovered = reopened.recover_interrupted_tasks()
    assert len(recovered) == 1
    assert recovered[0].task_id == created.task_id
    assert recovered[0].status == "INTERRUPTED"
    assert recovered[0].attempt_count == 1
    assert reopened.recover_interrupted_tasks() == ()




def test_pending_task_is_marked_interrupted_after_process_death(tmp_path):
    path, store = _setup(tmp_path)
    pending = store.create_task(
        "TECHNICAL_ANALYSIS", idempotency_key="analysis-pending-0001"
    )

    reopened = SQLiteLocalTaskStore(path)
    recovered = reopened.recover_interrupted_tasks()

    assert len(recovered) == 1
    assert recovered[0].task_id == pending.task_id
    assert recovered[0].status == "INTERRUPTED"
    events = reopened.events(pending.task_id)
    assert events[-1]["event_type"] == "INTERRUPTED"
    assert events[-1]["from_status"] == "PENDING"
    assert reopened.recover_interrupted_tasks() == ()


def test_checkpoint_survives_interruption_and_resume_requires_revalidation(tmp_path):
    path, store = _setup(tmp_path)
    task = store.create_task("OHLCV_DOWNLOAD", idempotency_key="ohlcv-task-0001")
    store.start_task(task.task_id)
    checkpoint = {"symbol": "BTCUSDT", "interval": "1h", "last_closed_candle": "2026-12-14T10:00:00Z"}
    saved = store.save_checkpoint(task.task_id, checkpoint)
    assert saved.checkpoint == checkpoint

    reopened = SQLiteLocalTaskStore(path)
    reopened.recover_interrupted_tasks()
    interrupted = reopened.get_task(task.task_id)
    assert interrupted.status == "INTERRUPTED"
    assert interrupted.checkpoint == checkpoint

    with pytest.raises(LocalTaskStateError, match="revalidación"):
        reopened.resume_task(task.task_id, revalidated=False)
    resumed = reopened.resume_task(task.task_id, revalidated=True)
    assert resumed.status == "RUNNING"
    assert resumed.attempt_count == 2
    assert resumed.checkpoint == checkpoint


def test_task_state_machine_rejects_invalid_transitions_and_preserves_history(tmp_path):
    path, store = _setup(tmp_path)
    task = store.create_task("PAPER_EVALUATION", idempotency_key="paper-eval-task-01")
    with pytest.raises(LocalTaskStateError):
        store.complete_task(task.task_id)

    store.start_task(task.task_id)
    completed = store.complete_task(task.task_id)
    assert completed.status == "COMPLETED"
    with pytest.raises(LocalTaskStateError):
        store.start_task(task.task_id)

    with sqlite3.connect(path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE paper_local_task_events SET event_type='FAILED' WHERE task_id=?",
                (task.task_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "DELETE FROM paper_local_task_events WHERE task_id=?",
                (task.task_id,),
            )
    assert [event["event_type"] for event in store.events(task.task_id)] == [
        "CREATED", "STARTED", "COMPLETED"
    ]


def test_failed_and_cancelled_tasks_are_terminal(tmp_path):
    _path, store = _setup(tmp_path)
    failed = store.create_task("DIAGNOSTIC", idempotency_key="diagnostic-task-01")
    store.start_task(failed.task_id)
    failed = store.fail_task(failed.task_id, error_code="NETWORK_TIMEOUT")
    assert failed.status == "FAILED"
    assert failed.last_error_code == "NETWORK_TIMEOUT"

    cancelled = store.create_task("MARKET_SCAN", idempotency_key="market-scan-cancel-01")
    cancelled = store.cancel_task(cancelled.task_id)
    assert cancelled.status == "CANCELLED"


def test_invalid_task_types_and_oversized_checkpoints_are_rejected(tmp_path):
    _path, store = _setup(tmp_path)
    with pytest.raises(ValueError, match="Tipo de tarea"):
        store.create_task("LIVE_ORDER", idempotency_key="live-order-task-01")

    task = store.create_task("DIAGNOSTIC", idempotency_key="diagnostic-task-02")
    store.start_task(task.task_id)
    with pytest.raises(ValueError, match="16 KiB"):
        store.save_checkpoint(task.task_id, {"data": "x" * 17000})



def test_competing_terminal_transitions_are_serialized_and_audited_once(tmp_path):
    _path, store = _setup(tmp_path)
    task = store.create_task("TECHNICAL_ANALYSIS", idempotency_key="analysis-race-0001")
    store.start_task(task.task_id)
    barrier = Barrier(2)

    def complete():
        barrier.wait()
        try:
            return store.complete_task(task.task_id).status
        except LocalTaskStateError:
            return "REJECTED"

    def fail():
        barrier.wait()
        try:
            return store.fail_task(task.task_id, error_code="TEST_FAILURE").status
        except LocalTaskStateError:
            return "REJECTED"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = [executor.submit(complete), executor.submit(fail)]
        outcomes = [future.result(timeout=10) for future in results]

    final = store.get_task(task.task_id)
    assert final.status in {"COMPLETED", "FAILED"}
    assert outcomes.count("REJECTED") == 1
    assert sum(outcome in {"COMPLETED", "FAILED"} for outcome in outcomes) == 1
    terminal_events = [
        event for event in store.events(task.task_id)
        if event["event_type"] in {"COMPLETED", "FAILED", "CANCELLED"}
    ]
    assert len(terminal_events) == 1
    assert terminal_events[0]["to_status"] == final.status
