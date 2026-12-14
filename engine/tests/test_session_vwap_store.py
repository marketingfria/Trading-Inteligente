from datetime import datetime, timezone
from decimal import Decimal
import sqlite3

import pytest

from trading_engine.android_database import connect_local_database
from trading_engine.session_vwap_store import (
    SessionVWAPRecord,
    SessionVWAPStoreError,
    SQLiteSessionVWAPStore,
)

START = datetime(2026, 12, 11, tzinfo=timezone.utc)
CAPTURE = datetime(2026, 12, 11, 12, 0, 30, tzinfo=timezone.utc)
CLOSE = datetime(2026, 12, 11, 11, 59, 59, 999000, tzinfo=timezone.utc)


def ready_record(**changes):
    values = dict(
        symbol="BTCUSDT",
        session_start=START,
        status="READY",
        captured_at=CAPTURE,
        candle_count=720,
        expected_count=720,
        base_volume=Decimal("12.500"),
        last_candle_close=CLOSE,
        value=Decimal("65432.12345678"),
    )
    values.update(changes)
    return SessionVWAPRecord(**values)


def test_v15_schema_keeps_existing_analysis_and_vwap_tables(tmp_path):
    path = tmp_path / "vwap.sqlite3"
    connection = connect_local_database(path)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 15
        connection.execute(
            """INSERT INTO market_analysis_latest (
                provider, symbol, interval, status, bar_count, last_closed_at,
                last_close, rsi_14, ema_12, ema_26, macd_12_26,
                macd_signal_9, macd_histogram, calculated_at,
                bollinger_middle_20, bollinger_upper_20_2, bollinger_lower_20_2
            ) VALUES ('BINANCE_SPOT','BTCUSDT','1m','READY',100,
                '2026-12-11T12:00:00Z','65000','50','64990','64980',
                '10','9','1','2026-12-11T12:01:00Z','64900','65000','64800')"""
        )
        row = connection.execute(
            "SELECT bollinger_middle_20 FROM market_analysis_latest WHERE symbol='BTCUSDT'"
        ).fetchone()
        assert row[0] == "64900"
        assert connection.execute(
            "SELECT COUNT(*) FROM market_session_vwap_latest"
        ).fetchone()[0] == 0
    finally:
        connection.close()


def test_v11_database_migrates_to_v15_without_losing_existing_data(tmp_path):
    from trading_engine.android_database import MIGRATIONS, migrate_database

    connection = sqlite3.connect(tmp_path / "legacy-v11.sqlite3")
    connection.row_factory = sqlite3.Row
    try:
        assert migrate_database(connection, migrations=MIGRATIONS[:-4]) == 11
        connection.execute(
            """INSERT INTO paper_portfolios(portfolio_id, currency)
            VALUES ('paper-main', 'USDT')"""
        )
        connection.execute(
            """INSERT INTO paper_ledger_entries
            (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
            VALUES ('deposit-1','paper-main','INITIAL_DEPOSIT','100','USDT','Initial','init-1')"""
        )
        connection.execute(
            """INSERT INTO market_quote_latest
            (provider,symbol,bid,ask,last,source_event_at,received_at,age_ms,status)
            VALUES ('BINANCE_SPOT','BTCUSDT','64999','65001','65000',
            '2026-12-11T12:00:00Z','2026-12-11T12:00:00Z',0,'FRESH')"""
        )
        connection.commit()
        assert migrate_database(connection) == 15
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 15
        assert connection.execute("SELECT amount FROM paper_ledger_entries").fetchone()[0] == "100"
        assert connection.execute("SELECT last FROM market_quote_latest").fetchone()[0] == "65000"
        assert connection.execute(
            "SELECT COUNT(*) FROM market_session_vwap_latest"
        ).fetchone()[0] == 0
    finally:
        connection.close()


def test_ready_vwap_persists_decimal_exactly_and_reopens(tmp_path):
    path = tmp_path / "store.sqlite3"
    store = SQLiteSessionVWAPStore(path)
    saved = store.save(ready_record())
    assert saved["value"] == "65432.12345678"
    assert saved["base_volume"] == "12.500"
    reopened = SQLiteSessionVWAPStore(path)
    assert reopened.snapshot("BTCUSDT", START)["value"] == "65432.12345678"


def test_vwap_isolated_by_symbol_and_utc_session(tmp_path):
    store = SQLiteSessionVWAPStore(tmp_path / "store.sqlite3")
    store.save(ready_record())
    next_day = datetime(2026, 12, 12, tzinfo=timezone.utc)
    store.save(ready_record(symbol="ETHUSDT", value=Decimal("3000")))
    store.save(ready_record(session_start=next_day, captured_at=next_day.replace(hour=1), candle_count=60, expected_count=60,
                         last_candle_close=next_day.replace(hour=0, minute=59, second=59, microsecond=999000)))
    assert store.snapshot("BTCUSDT", START)["value"] == "65432.12345678"
    assert store.snapshot("ETHUSDT", START)["value"] == "3000"
    assert store.snapshot("BTCUSDT", next_day)["value"] == "65432.12345678"


def test_older_capture_cannot_replace_newer_record_and_equal_write_is_idempotent(tmp_path):
    store = SQLiteSessionVWAPStore(tmp_path / "store.sqlite3")
    first = ready_record()
    store.save(first)
    assert store.save(first)["value"] == "65432.12345678"
    with pytest.raises(SessionVWAPStoreError, match="anterior"):
        store.save(ready_record(captured_at=datetime(2026, 12, 11, 12, 0, 20, tzinfo=timezone.utc),
                                value=Decimal("65000")))
    newer = ready_record(captured_at=datetime(2026, 12, 11, 12, 1, 30, tzinfo=timezone.utc),
                         value=Decimal("65500"))
    store.save(newer)
    assert store.snapshot("BTCUSDT", START)["value"] == "65500"


@pytest.mark.parametrize("record", [
    ready_record(candle_count=719),
    ready_record(base_volume=Decimal("0")),
    ready_record(value=Decimal("0")),
    ready_record(last_candle_close=None),
    ready_record(session_start=datetime(2026, 12, 11, 0, 1, tzinfo=timezone.utc)),
    ready_record(expected_count=1440, candle_count=1440),
])
def test_invalid_ready_records_are_rejected(tmp_path, record):
    store = SQLiteSessionVWAPStore(tmp_path / "store.sqlite3")
    with pytest.raises(SessionVWAPStoreError):
        store.save(record)


def test_incomplete_and_no_volume_states_never_store_vwap(tmp_path):
    store = SQLiteSessionVWAPStore(tmp_path / "store.sqlite3")
    incomplete = SessionVWAPRecord(
        symbol="BTCUSDT", session_start=START, status="INCOMPLETE",
        captured_at=CAPTURE, candle_count=719, expected_count=720,
        base_volume=Decimal("5"), value=None,
    )
    no_volume = SessionVWAPRecord(
        symbol="ETHUSDT", session_start=START, status="NO_VOLUME",
        captured_at=CAPTURE, candle_count=720, expected_count=720,
        base_volume=Decimal("0"), last_candle_close=CLOSE, value=None,
    )
    assert store.save(incomplete)["value"] is None
    assert store.save(no_volume)["status"] == "NO_VOLUME"


def test_error_state_requires_bounded_error_code_and_no_value(tmp_path):
    store = SQLiteSessionVWAPStore(tmp_path / "store.sqlite3")
    record = SessionVWAPRecord(
        symbol="BTCUSDT", session_start=START, status="ERROR",
        captured_at=CAPTURE, candle_count=0, expected_count=720,
        base_volume=Decimal("0"), error_code="PUBLIC_DATA_FAILURE",
    )
    assert store.save(record)["error_code"] == "PUBLIC_DATA_FAILURE"
    with pytest.raises(SessionVWAPStoreError):
        store.save(SessionVWAPRecord(
            symbol="ETHUSDT", session_start=START, status="ERROR",
            captured_at=CAPTURE, candle_count=0, expected_count=720,
            base_volume=Decimal("0"), value=Decimal("10"), error_code="BAD",
        ))


def test_store_does_not_allow_delete_of_session_state(tmp_path):
    path = tmp_path / "store.sqlite3"
    SQLiteSessionVWAPStore(path).save(ready_record())
    connection = connect_local_database(path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM market_session_vwap_latest")
    finally:
        connection.close()
