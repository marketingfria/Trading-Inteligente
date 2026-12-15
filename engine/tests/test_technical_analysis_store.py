from datetime import datetime, timezone
import sqlite3

import pytest

from trading_engine.technical_analysis_store import (
    SQLiteTechnicalAnalysisStore,
    TechnicalAnalysisStoreError,
)
from trading_engine.local_task_store import SQLiteLocalTaskStore


def _analysis(**changes):
    result = {
        "status": "READY",
        "symbol": "BTCUSDT",
        "interval": "1m",
        "bar_count": 100,
        "last_closed_at": "2026-01-01T00:01:00+00:00",
        "last_close": "65000.125",
        "indicators": {
            "rsi_14": "55.25",
            "ema_12": "64990.1",
            "ema_26": "64980.2",
            "ema_50": "64970.3",
            "ema_200": None,
            "atr_14": "125.5",
            "di_plus_14": "22.5",
            "di_minus_14": "8.5",
            "dx_14": "45.0",
            "adx_14": "31.25",
            "bollinger_middle_20": "65000",
            "bollinger_upper_20_2": "65200",
            "bollinger_lower_20_2": "64800",
            "volume_base_last": "12.5",
            "volume_base_sma20_previous": "10",
            "relative_volume20": "1.25",
            "volume_status": "READY",
            "range_high20": "65200",
            "range_low20": "64800",
            "range_position": "INSIDE_PRIOR_RANGE",
            "atr_percent": "0.1930769",
            "bollinger_bandwidth_percent": "0.6153846",
            "directional_structure": "UP",
            "directional_pressure": "UP",
            "macd_12_26": "9.9",
            "macd_signal_9": "8.8",
            "macd_histogram": "1.1",
        },
        "recommendation": None,
        "strategy_evaluation_enabled": False,
        "execution_authorized": False,
    }
    result.update(changes)
    return result


def test_saves_and_reopens_latest_analysis_from_local_sqlite(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLiteTechnicalAnalysisStore(path)

    saved = store.save(_analysis())
    reopened = SQLiteTechnicalAnalysisStore(path).snapshot("BTCUSDT", "1m")

    assert saved["status"] == "READY"
    assert saved["indicators"]["rsi_14"] == "55.25"
    assert reopened is not None
    assert reopened["last_close"] == "65000.125"
    assert reopened["indicators"]["macd_histogram"] == "1.1"
    assert reopened["indicators"]["ema_50"] == "64970.3"
    assert reopened["indicators"]["ema_200"] is None
    assert reopened["indicators"]["atr_14"] == "125.5"
    assert reopened["indicators"]["di_plus_14"] == "22.5"
    assert reopened["indicators"]["di_minus_14"] == "8.5"
    assert reopened["indicators"]["dx_14"] == "45.0"
    assert reopened["indicators"]["adx_14"] == "31.25"
    assert reopened["indicators"]["bollinger_middle_20"] == "65000"
    assert reopened["indicators"]["bollinger_upper_20_2"] == "65200"
    assert reopened["indicators"]["bollinger_lower_20_2"] == "64800"
    assert reopened["indicators"]["volume_base_last"] == "12.5"
    assert reopened["indicators"]["volume_base_sma20_previous"] == "10"
    assert reopened["indicators"]["relative_volume20"] == "1.25"
    assert reopened["indicators"]["volume_status"] == "READY"
    assert reopened["indicators"]["range_high20"] == "65200"
    assert reopened["indicators"]["range_low20"] == "64800"
    assert reopened["indicators"]["range_position"] == "INSIDE_PRIOR_RANGE"
    assert reopened["indicators"]["atr_percent"] == "0.1930769"
    assert reopened["indicators"]["bollinger_bandwidth_percent"] == "0.6153846"
    assert reopened["indicators"]["directional_structure"] == "UP"
    assert reopened["indicators"]["directional_pressure"] == "UP"
    assert reopened["recommendation"] is None
    assert reopened["execution_authorized"] is False


def test_new_analysis_replaces_only_same_symbol_and_interval(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    store.save(_analysis())
    updated = _analysis(
        last_close="65100", bar_count=120,
        last_closed_at="2026-01-01T00:02:00+00:00",
    )
    saved = store.save(updated)

    assert saved["last_close"] == "65100"
    assert saved["bar_count"] == 120
    assert store.snapshot("BTCUSDT", "5m") is None


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "ERROR"},
        {"bar_count": 33},
        {"bar_count": 501},
        {"symbol": "BTC/USDT"},
        {"interval": "1mo"},
        {"last_close": "NaN"},
        {"indicators": {"rsi_14": "101"}},
        {"indicators": {**_analysis()["indicators"], "atr_14": "-1"}},
        {"indicators": {**_analysis()["indicators"], "adx_14": "100.1"}},
        {"indicators": {**_analysis()["indicators"], "di_plus_14": "-0.1"}},
        {"indicators": {**_analysis()["indicators"], "bollinger_middle_20": "NaN"}},
        {"indicators": {**_analysis()["indicators"], "bollinger_upper_20_2": None}},
        {"indicators": {**_analysis()["indicators"], "bollinger_lower_20_2": "65300"}},
    ],
)
def test_rejects_invalid_or_unready_analysis(changes, tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    with pytest.raises(TechnicalAnalysisStoreError):
        store.save(_analysis(**changes))
    assert store.snapshot("BTCUSDT", "1m") is None


def test_database_schema_is_version_sixteen_and_analysis_is_durable(tmp_path):
    path = tmp_path / "paper.sqlite3"
    SQLiteTechnicalAnalysisStore(path).save(_analysis())
    import sqlite3
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 17
        assert connection.execute(
            "SELECT COUNT(*) FROM paper_schema_migrations"
        ).fetchone()[0] == 17
        assert connection.execute(
            "SELECT COUNT(*) FROM market_analysis_latest"
        ).fetchone()[0] == 1


def test_older_or_duplicate_candle_snapshot_cannot_replace_newer_analysis(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    newest = _analysis(last_close="66000", last_closed_at="2026-01-01T00:05:00+00:00")
    older = _analysis(last_close="64000", last_closed_at="2026-01-01T00:04:00+00:00")
    store.save(newest)

    saved_older = store.save(older)
    saved_duplicate = store.save(newest)
    current = store.snapshot("BTCUSDT", "1m")

    assert saved_older["last_close"] == "66000"
    assert saved_duplicate["last_close"] == "66000"
    assert current["last_closed_at"] == "2026-01-01T00:05:00Z"
    assert current["last_close"] == "66000"


def test_snapshot_reports_freshness_using_interval_aware_age(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    store.save(_analysis(last_closed_at="2026-01-01T00:01:00+00:00"))

    fresh = store.snapshot(
        "BTCUSDT", "1m",
        now=datetime(2026, 1, 1, 0, 2, 0, tzinfo=timezone.utc),
    )
    stale = store.snapshot(
        "BTCUSDT", "1m",
        now=datetime(2026, 1, 1, 0, 3, 10, tzinfo=timezone.utc),
    )
    future = store.snapshot(
        "BTCUSDT", "1m",
        now=datetime(2026, 1, 1, 0, 0, 50, tzinfo=timezone.utc),
    )

    assert fresh["freshness_status"] == "FRESH"
    assert fresh["age_ms"] == 60_000
    assert fresh["freshness_limit_ms"] == 125_000
    assert stale["freshness_status"] == "STALE"
    assert stale["age_ms"] == 130_000
    assert future["freshness_status"] == "STALE"
    assert future["age_ms"] == -10_000


def test_reopened_old_analysis_is_marked_stale_not_deleted(tmp_path):
    path = tmp_path / "paper.sqlite3"
    SQLiteTechnicalAnalysisStore(path).save(
        _analysis(last_closed_at="2026-01-01T00:01:00+00:00")
    )

    reopened = SQLiteTechnicalAnalysisStore(path).snapshot(
        "BTCUSDT", "1m",
        now=datetime(2026, 1, 1, 0, 10, 0, tzinfo=timezone.utc),
    )

    assert reopened["freshness_status"] == "STALE"
    assert reopened["last_close"] == "65000.125"
    assert reopened["indicators"]["rsi_14"] == "55.25"


def test_snapshot_rejects_naive_clock_for_freshness(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    store.save(_analysis())
    with pytest.raises(TechnicalAnalysisStoreError, match="zona horaria"):
        store.snapshot("BTCUSDT", "1m", now=datetime(2026, 1, 1))



def _batch_items(base_minute):
    intervals = (("1m", 1), ("5m", 5), ("15m", 15), ("1h", 0), ("4h", 0))
    result = []
    for interval, close_minute in intervals:
        if interval in {"1h", "4h"}:
            # Higher-timeframe candles may legitimately remain unchanged between captures.
            closed_at = "2026-01-01T00:00:00+00:00"
            close = "65000"
        else:
            closed_at = f"2026-01-01T00:{base_minute + close_minute:02d}:00+00:00"
            close = str(65000 + base_minute + close_minute)
        result.append(_analysis(
            interval=interval,
            last_closed_at=closed_at,
            last_close=close,
        ))
    return result


def test_save_batch_persists_five_timeframes_with_one_capture_identity(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    saved = store.save_batch(
        _batch_items(0), capture_id="capture-001",
        captured_at="2026-01-01T00:16:00+00:00",
    )
    assert tuple(item["interval"] for item in saved) == ("1m", "5m", "15m", "1h", "4h")
    assert {item["capture_id"] for item in saved} == {"capture-001"}
    assert {item["captured_at"] for item in saved} == {"2026-01-01T00:16:00.000000Z"}

    reopened = store.snapshot_batch(
        "BTCUSDT", now=datetime(2026, 1, 1, 0, 17, tzinfo=timezone.utc)
    )
    assert reopened["status"] == "INCOMPLETE"
    assert {item["capture_id"] for item in reopened["intervals"]} == {"capture-001"}
    assert {item["captured_at"] for item in reopened["intervals"]} == {"2026-01-01T00:16:00.000000Z"}
    assert tuple(item["interval"] for item in reopened["intervals"]) == ("1m", "5m", "15m", "1h", "4h")
    assert set(reopened["stale_intervals"]) == {"1m", "5m"}


def test_batch_reuses_unchanged_higher_timeframe_candles_only_when_identical(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    first = store.save_batch(
        _batch_items(0), capture_id="first", captured_at="2026-01-01T00:16:00Z"
    )
    second = store.save_batch(
        _batch_items(10), capture_id="second", captured_at="2026-01-01T00:31:00Z"
    )
    assert [item["interval"] for item in second] == ["1m", "5m", "15m", "1h", "4h"]
    assert {item["capture_id"] for item in second} == {"second"}
    assert second[3]["last_closed_at"] == first[3]["last_closed_at"]
    assert second[4]["last_closed_at"] == first[4]["last_closed_at"]

    changed = _batch_items(20)
    changed[3] = _analysis(
        interval="1h", last_closed_at="2026-01-01T00:00:00Z", last_close="65123"
    )
    with pytest.raises(TechnicalAnalysisStoreError, match="valores distintos"):
        store.save_batch(
            changed, capture_id="third", captured_at="2026-01-01T00:36:00Z"
        )
    current = store.snapshot_batch(
        "BTCUSDT", now=datetime(2026, 1, 1, 0, 37, tzinfo=timezone.utc)
    )
    assert {item["capture_id"] for item in current["intervals"]} == {"second"}


def test_save_batch_rejects_mixed_symbols_or_missing_intervals_before_writing(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    wrong_symbol = _batch_items(0)
    wrong_symbol[2] = _analysis(interval="15m", symbol="ETHUSDT")
    with pytest.raises(TechnicalAnalysisStoreError):
        store.save_batch(wrong_symbol, capture_id="c1", captured_at="2026-01-01T00:16:00Z")
    with pytest.raises(TechnicalAnalysisStoreError):
        store.save_batch(_batch_items(0)[:2], capture_id="c1", captured_at="2026-01-01T00:16:00Z")
    assert store.snapshot("BTCUSDT", "1m") is None


def test_stale_member_rejects_entire_batch_without_updating_other_intervals(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    store.save_batch(_batch_items(0), capture_id="first", captured_at="2026-01-01T00:16:00Z")
    incoming = _batch_items(10)
    incoming[1] = _analysis(
        interval="5m", last_closed_at="2026-01-01T00:04:00Z", last_close="64000"
    )
    with pytest.raises(TechnicalAnalysisStoreError, match="antiguo o duplicado"):
        store.save_batch(incoming, capture_id="second", captured_at="2026-01-01T00:31:00Z")
    current = store.snapshot_batch(
        "BTCUSDT", now=datetime(2026, 1, 1, 0, 32, tzinfo=timezone.utc)
    )
    assert current["status"] == "INCOMPLETE"
    assert {item["capture_id"] for item in current["intervals"]} == {"first"}


def test_batch_write_rolls_back_all_intervals_when_one_insert_fails(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLiteTechnicalAnalysisStore(path)
    store.save_batch(_batch_items(0), capture_id="first", captured_at="2026-01-01T00:16:00Z")
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            """CREATE TRIGGER fail_second_batch_interval
            BEFORE INSERT ON market_analysis_latest
            WHEN NEW.interval='5m'
            BEGIN SELECT RAISE(ABORT, 'injected batch failure'); END"""
        )
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(sqlite3.IntegrityError, match="injected batch failure"):
        store.save_batch(_batch_items(20), capture_id="second", captured_at="2026-01-01T00:36:00Z")

    current = store.snapshot_batch(
        "BTCUSDT", now=datetime(2026, 1, 1, 0, 37, tzinfo=timezone.utc)
    )
    assert current["status"] == "INCOMPLETE"
    assert {item["capture_id"] for item in current["intervals"]} == {"first"}



def test_single_interval_save_invalidates_previous_batch_identity(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    store.save_batch(_batch_items(0), capture_id="first", captured_at="2026-01-01T00:16:00Z")
    # A strictly newer row is persisted and must lose the old batch identity.
    store.save(_analysis(last_closed_at="2026-01-01T00:02:00Z", last_close="66000"))
    result = store.snapshot_batch(
        "BTCUSDT", now=datetime(2026, 1, 1, 0, 17, tzinfo=timezone.utc)
    )
    assert result["status"] == "INCOMPLETE"
    assert result["capture_id"] is None
    assert "1m" in result["uncorrelated_intervals"]


def test_batch_rejects_candle_closing_after_server_capture_time(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    invalid = _batch_items(0)
    invalid[2] = _analysis(
        interval="15m", last_closed_at="2026-01-01T00:17:00Z", last_close="66000"
    )
    with pytest.raises(TechnicalAnalysisStoreError, match="después de la captura"):
        store.save_batch(invalid, capture_id="late", captured_at="2026-01-01T00:16:00Z")
    assert store.snapshot("BTCUSDT", "1m") is None



def test_snapshot_batch_rejects_five_legacy_rows_without_shared_capture(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    closed_at = "2026-01-01T00:29:00+00:00"
    for interval in ("1m", "5m", "15m", "1h", "4h"):
        store.save(_analysis(interval=interval, last_closed_at=closed_at))

    result = store.snapshot_batch(
        "BTCUSDT", now=datetime(2026, 1, 1, 0, 29, 30, tzinfo=timezone.utc)
    )

    assert result["status"] == "INCOMPLETE"
    assert result["capture_id"] is None
    assert result["uncorrelated_intervals"] == ("1m", "5m", "15m", "1h", "4h")


def test_snapshot_batch_marks_mixed_legacy_and_coordinated_rows_incomplete(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    closed_at = "2026-01-01T00:29:00+00:00"
    coordinated = tuple(
        _analysis(interval=interval, last_closed_at=closed_at)
        for interval in ("1m", "5m", "15m", "1h", "4h")
    )
    store.save_batch(
        coordinated,
        capture_id="coordinated-mixed-001",
        captured_at="2026-01-01T00:29:30+00:00",
    )
    # A later single-interval write intentionally removes that row's batch identity.
    store.save(_analysis(
        interval="1m", last_closed_at="2026-01-01T00:29:01+00:00"
    ))

    result = store.snapshot_batch(
        "BTCUSDT", now=datetime(2026, 1, 1, 0, 29, 30, tzinfo=timezone.utc)
    )

    assert result["status"] == "INCOMPLETE"
    assert result["capture_id"] is None
    assert result["captured_at"] is None
    assert result["uncorrelated_intervals"] == ("1m", "5m", "15m", "1h", "4h")
    assert result["missing_intervals"] == ()


def test_snapshot_batch_marks_missing_intervals_incomplete(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    result = store.snapshot_batch(
        "BTCUSDT", now=datetime(2026, 1, 1, 0, 17, tzinfo=timezone.utc)
    )
    assert result["status"] == "INCOMPLETE"
    assert result["capture_id"] is None
    assert result["missing_intervals"] == ("1m", "5m", "15m", "1h", "4h")


def test_analysis_result_and_task_completion_commit_atomically(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLiteTechnicalAnalysisStore(path)
    tasks = SQLiteLocalTaskStore(path)
    task = tasks.create_task(
        "TECHNICAL_ANALYSIS", idempotency_key="analysis-atomic-success-01"
    )
    tasks.start_task(task.task_id)

    saved, completed = tasks.complete_with_result(
        task.task_id,
        lambda connection: store.save(
            _analysis(), task_id=task.task_id, connection=connection
        ),
    )

    assert completed.status == "COMPLETED"
    assert saved["task_id"] == task.task_id
    persisted = store.snapshot("BTCUSDT", "1m")
    assert persisted["task_id"] == task.task_id
    assert tasks.events(task.task_id)[-1]["event_type"] == "COMPLETED"


def test_analysis_write_rolls_back_if_task_completion_fails(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLiteTechnicalAnalysisStore(path)
    tasks = SQLiteLocalTaskStore(path)
    task = tasks.create_task(
        "TECHNICAL_ANALYSIS", idempotency_key="analysis-atomic-rollback-01"
    )
    tasks.start_task(task.task_id)

    def persist_then_fail(connection):
        store.save(_analysis(), task_id=task.task_id, connection=connection)
        raise RuntimeError("simulated interruption before commit")

    with pytest.raises(RuntimeError, match="simulated interruption"):
        tasks.complete_with_result(task.task_id, persist_then_fail)

    assert tasks.get_task(task.task_id).status == "RUNNING"
    assert store.snapshot("BTCUSDT", "1m") is None


def test_multitimeframe_result_batch_is_linked_to_task_atomically(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLiteTechnicalAnalysisStore(path)
    tasks = SQLiteLocalTaskStore(path)
    task = tasks.create_task(
        "TECHNICAL_ANALYSIS", idempotency_key="analysis-batch-atomic-01"
    )
    tasks.start_task(task.task_id)

    saved, completed = tasks.complete_with_result(
        task.task_id,
        lambda connection: store.save_batch(
            _batch_items(0),
            capture_id="capture-task-atomic",
            captured_at="2026-01-01T00:16:00Z",
            task_id=task.task_id,
            connection=connection,
        ),
    )

    assert completed.status == "COMPLETED"
    assert len(saved) == 3
    assert {item["task_id"] for item in saved} == {task.task_id}
    assert {
        store.snapshot("BTCUSDT", interval)["task_id"]
        for interval in ("1m", "5m", "15m", "1h", "4h")
    } == {task.task_id}
