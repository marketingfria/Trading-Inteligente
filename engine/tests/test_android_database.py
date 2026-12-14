import sqlite3

import pytest

from trading_engine.android_database import (
    LocalDatabaseError,
    MIGRATIONS,
    SQLiteMigration,
    connect_local_database,
    migrate_database,
)


def test_connect_creates_versioned_private_store_and_enables_safe_pragmas(tmp_path):
    path = tmp_path / "private" / "trading.sqlite3"

    connection = connect_local_database(path)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 16
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert str(connection.execute("PRAGMA journal_mode").fetchone()[0]).lower() == "wal"
        assert connection.execute(
            "SELECT COUNT(*) FROM paper_schema_migrations"
        ).fetchone()[0] == 16
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='paper_store_metadata'"
        ).fetchone() is not None
    finally:
        connection.close()


def test_reopening_database_does_not_repeat_migrations(tmp_path):
    path = tmp_path / "trading.sqlite3"
    first = connect_local_database(path)
    first.close()

    second = connect_local_database(path)
    try:
        assert second.execute("PRAGMA user_version").fetchone()[0] == 16
        assert second.execute(
            "SELECT COUNT(*) FROM paper_schema_migrations"
        ).fetchone()[0] == 16
    finally:
        second.close()


def test_migration_history_cannot_be_updated_or_deleted(tmp_path):
    connection = connect_local_database(tmp_path / "trading.sqlite3")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE paper_schema_migrations SET name='changed' WHERE version=1"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM paper_schema_migrations WHERE version=1")
    finally:
        connection.close()


def test_database_rejects_a_schema_version_newer_than_the_app(tmp_path):
    connection = sqlite3.connect(tmp_path / "future.sqlite3", isolation_level=None)
    try:
        connection.execute("PRAGMA user_version = 99")
        with pytest.raises(LocalDatabaseError, match="más reciente"):
            migrate_database(connection)
    finally:
        connection.close()


def test_database_rejects_migration_checksum_drift(tmp_path):
    connection = connect_local_database(tmp_path / "drift.sqlite3")
    try:
        connection.execute("DROP TRIGGER paper_schema_migrations_no_update")
        connection.execute(
            "UPDATE paper_schema_migrations SET checksum='invalid' WHERE version=1"
        )
        with pytest.raises(LocalDatabaseError, match="checksum"):
            migrate_database(connection)
    finally:
        connection.close()


def test_failed_migration_rolls_back_ddl_history_and_user_version(tmp_path):
    connection = connect_local_database(tmp_path / "rollback.sqlite3")
    migration_set = MIGRATIONS + (
        SQLiteMigration(
            version=15,
            name="failing_test_migration",
            statements=(
                "CREATE TABLE should_rollback (id INTEGER PRIMARY KEY)",
                "THIS IS NOT VALID SQL",
            ),
        ),
    )
    try:
        with pytest.raises(LocalDatabaseError, match="instrucciones SQL|No se pudo migrar|migraciones deben ser consecutivas"):
            migrate_database(connection, migrations=migration_set)
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 16
        assert connection.execute(
            "SELECT COUNT(*) FROM paper_schema_migrations"
        ).fetchone()[0] == 16
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='should_rollback'"
        ).fetchone() is None
    finally:
        connection.close()


def test_migration_set_must_be_contiguous(tmp_path):
    connection = sqlite3.connect(":memory:", isolation_level=None)
    try:
        invalid = (
            SQLiteMigration(1, "one", ("CREATE TABLE one_table (id INTEGER)",)),
            SQLiteMigration(3, "three", ("CREATE TABLE three_table (id INTEGER)",)),
        )
        with pytest.raises(LocalDatabaseError, match="consecutivas"):
            migrate_database(connection, migrations=invalid)
    finally:
        connection.close()


def test_memory_database_is_supported_for_unit_tests():
    connection = connect_local_database(":memory:")
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 16
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        connection.close()


def test_v12_to_v13_adds_volume_columns_without_changing_session_vwap(tmp_path):
    connection = sqlite3.connect(tmp_path / "v12.sqlite3", isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        migrate_database(connection, migrations=MIGRATIONS[:12])
        connection.execute(
            """INSERT INTO market_session_vwap_latest
            (provider, symbol, session_start, status, last_candle_close,
             captured_at, candle_count, expected_count, base_volume, value, error_code)
            VALUES ('BINANCE_SPOT', 'BTCUSDT', '2026-01-01T00:00:00Z',
             'READY', '2026-01-01T00:00:59.999Z', '2026-01-01T00:01:00Z',
             1, 1, '1', '100', NULL)"""
        )
        migrate_database(connection, migrations=MIGRATIONS[:13])
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 13
        row = connection.execute(
            "SELECT status, value FROM market_session_vwap_latest WHERE symbol='BTCUSDT'"
        ).fetchone()
        assert tuple(row) == ("READY", "100")
        columns = {
            item[1] for item in connection.execute(
                "PRAGMA table_info(market_analysis_latest)"
            ).fetchall()
        }
        assert {
            "volume_base_last", "volume_base_sma20_previous", "relative_volume20",
            "volume_status", "range_high20", "range_low20", "range_position",
        } <= columns
    finally:
        connection.close()


def test_schema_v11_preserves_existing_policies_and_adds_risk_policy_table(tmp_path):
    connection = connect_local_database(tmp_path / "paper.sqlite3")
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 16
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "paper_local_cost_policies" in tables
        assert "paper_local_market_rules" in tables
        assert connection.execute(
            "SELECT COUNT(*) FROM paper_schema_migrations WHERE version=8"
        ).fetchone()[0] == 1
        assert "paper_local_risk_policies" in tables
    finally:
        connection.close()


def test_local_cost_policy_requires_approval_metadata_and_is_versioned(tmp_path):
    connection = connect_local_database(tmp_path / "paper.sqlite3")
    try:
        values = (
            "policy-1", "BTCUSDT", "USDT", 1, "0.001", "0.002",
            "DRAFT", "2026-12-11T00:00:00Z", None, None, None,
        )
        connection.execute(
            """INSERT INTO paper_local_cost_policies
            (policy_id, symbol, quote_currency, version, fee_rate,
             slippage_buffer_rate, status, created_at, approved_at, approved_by,
             approval_reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            values,
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """UPDATE paper_local_cost_policies
                SET fee_rate='0.5' WHERE policy_id='policy-1'"""
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """UPDATE paper_local_cost_policies SET status='APPROVED'
                WHERE policy_id='policy-1'"""
            )
        connection.execute(
            """UPDATE paper_local_cost_policies
            SET status='APPROVED', approved_at='2026-12-11T00:01:00Z',
                approved_by='operator', approval_reason='Explicit approval'
            WHERE policy_id='policy-1'"""
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """INSERT INTO paper_local_cost_policies
                (policy_id, symbol, quote_currency, version, fee_rate,
                 slippage_buffer_rate, status, created_at, approved_at,
                 approved_by, approval_reason)
                VALUES ('policy-2', 'BTCUSDT', 'USDT', 2, '0.002', '0.003',
                'APPROVED', '2026-12-11T00:02:00Z', '2026-12-11T00:03:00Z',
                'operator', 'Second approval')"""
            )
    finally:
        connection.close()


def test_local_market_rule_requires_validation_before_approval(tmp_path):
    connection = connect_local_database(tmp_path / "paper.sqlite3")
    try:
        connection.execute(
            """INSERT INTO paper_local_market_rules
            (rule_id, symbol, quote_currency, base_asset, version, provider,
             source_reference, captured_at, tick_size, min_price, max_price,
             step_size, min_quantity, max_quantity, min_notional,
             percent_price_multiplier_up, percent_price_multiplier_down,
             percent_price_avg_price_mins, validation_status, status, created_at,
             approved_at, approved_by, approval_reason)
            VALUES ('rule-1', 'BTCUSDT', 'USDT', 'BTC', 1, 'BINANCE_SPOT',
             'exchangeInfo:BTCUSDT', '2026-12-11T00:00:00Z', '0.01', '0.01',
             '0', '0.00001', '0.00001', '9000', '5', NULL, NULL, NULL,
             'PENDING', 'DRAFT', '2026-12-11T00:00:00Z', NULL, NULL, NULL)"""
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """UPDATE paper_local_market_rules
                SET status='APPROVED', approved_at='2026-12-11T00:01:00Z',
                    approved_by='operator', approval_reason='Approved'
                WHERE rule_id='rule-1'"""
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE paper_local_market_rules SET tick_size='0.1' WHERE rule_id='rule-1'"
            )
    finally:
        connection.close()

def test_market_rule_validation_has_one_way_transition_and_then_allows_approval(tmp_path):
    connection = connect_local_database(tmp_path / "market-rule.sqlite3")
    try:
        connection.execute(
            """INSERT INTO paper_local_market_rules
            (rule_id, symbol, quote_currency, base_asset, version, provider,
             source_reference, captured_at, tick_size, min_price, max_price,
             step_size, min_quantity, max_quantity, min_notional,
             percent_price_multiplier_up, percent_price_multiplier_down,
             percent_price_avg_price_mins, validation_status, status, created_at,
             approved_at, approved_by, approval_reason)
            VALUES ('rule-v7', 'BTCUSDT', 'USDT', 'BTC', 1, 'BINANCE_SPOT',
             'exchangeInfo:BTCUSDT', '2026-12-11T00:00:00Z', '0.01', '0.01',
             '0', '0.00001', '0.00001', '9000', '5', NULL, NULL, NULL,
             'PENDING', 'DRAFT', '2026-12-11T00:00:00Z', NULL, NULL, NULL)"""
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE paper_local_market_rules SET validation_status='PENDING' WHERE rule_id='rule-v7'"
            )
        connection.execute(
            "UPDATE paper_local_market_rules SET validation_status='VALIDATED' WHERE rule_id='rule-v7'"
        )
        connection.execute(
            """UPDATE paper_local_market_rules
            SET status='APPROVED', approved_at='2026-12-11T00:01:00Z',
                approved_by='operator', approval_reason='Filters checked'
            WHERE rule_id='rule-v7'"""
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE paper_local_market_rules SET validation_status='PENDING' WHERE rule_id='rule-v7'"
            )
    finally:
        connection.close()



def test_risk_policy_draft_can_be_incomplete_then_freezes_after_validation(tmp_path):
    connection = connect_local_database(tmp_path / "risk-policy.sqlite3")
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 16
        connection.execute(
            """INSERT INTO paper_local_risk_policies
            (policy_id, scope, version, validation_status, status, created_at)
            VALUES ('risk-v1', 'GLOBAL_PAPER', 1, 'PENDING', 'DRAFT',
                    '2026-12-11T00:00:00Z')"""
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """UPDATE paper_local_risk_policies SET status='APPROVED',
                    approved_at='2026-12-11T00:01:00Z', approved_by='operator',
                    approval_reason='Incomplete' WHERE policy_id='risk-v1'"""
            )
        connection.execute(
            """UPDATE paper_local_risk_policies
            SET max_risk_per_trade_percent='1.0',
                max_open_exposure_percent='10.0',
                max_daily_loss_percent='2.0',
                max_open_orders=3, max_quote_age_seconds=30,
                max_spread_bps='15',
                allowed_symbols_json='["BTCUSDT"]',
                allowed_order_types_json='["LIMIT"]'
            WHERE policy_id='risk-v1'"""
        )
        connection.execute(
            """UPDATE paper_local_risk_policies SET validation_status='VALIDATED'
            WHERE policy_id='risk-v1'"""
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """UPDATE paper_local_risk_policies
                SET max_risk_per_trade_percent='2.0' WHERE policy_id='risk-v1'"""
            )
        connection.execute(
            """UPDATE paper_local_risk_policies
            SET status='APPROVED', approved_at='2026-12-11T00:02:00Z',
                approved_by='operator', approval_reason='Explicit review'
            WHERE policy_id='risk-v1'"""
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """INSERT INTO paper_local_risk_policies
                (policy_id, scope, version, validation_status, status, created_at)
                VALUES ('risk-v2', 'GLOBAL_PAPER', 2, 'PENDING', 'APPROVED',
                        '2026-12-11T00:03:00Z')"""
            )
    finally:
        connection.close()



def test_v9_database_migrates_to_v13_without_losing_existing_indicators(tmp_path):
    connection = sqlite3.connect(tmp_path / "legacy-v9.sqlite3")
    connection.row_factory = sqlite3.Row
    try:
        assert migrate_database(connection, migrations=MIGRATIONS[:-7]) == 9
        connection.execute(
            """INSERT INTO market_analysis_latest (
                provider, symbol, interval, status, bar_count, last_closed_at,
                last_close, rsi_14, ema_12, ema_26, macd_12_26,
                macd_signal_9, macd_histogram, calculated_at,
                ema_50, ema_200, atr_14
            ) VALUES (
                'BINANCE_SPOT', 'BTCUSDT', '1m', 'READY', 500,
                '2026-01-01T00:01:00Z', '65000', '55', '64990',
                '64980', '10', '9', '1', '2026-01-01T00:02:00Z',
                '64970', '64800', '125.5'
            )"""
        )
        connection.commit()
        assert migrate_database(connection) == 16
        row = connection.execute(
            "SELECT * FROM market_analysis_latest WHERE symbol='BTCUSDT'"
        ).fetchone()
        assert row["ema_50"] == "64970"
        assert row["ema_200"] == "64800"
        assert row["atr_14"] == "125.5"
        assert row["di_plus_14"] is None
        assert row["di_minus_14"] is None
        assert row["dx_14"] is None
        assert row["adx_14"] is None
        assert row["bollinger_middle_20"] is None
        assert row["bollinger_upper_20_2"] is None
        assert row["bollinger_lower_20_2"] is None
    finally:
        connection.close()

def test_v8_database_migrates_additively_through_v13_and_preserves_existing_analysis(tmp_path):
    path = tmp_path / "legacy-v8.sqlite3"
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        assert migrate_database(connection, migrations=MIGRATIONS[:-8]) == 8
        connection.execute(
            """INSERT INTO market_analysis_latest (
                provider, symbol, interval, status, bar_count, last_closed_at,
                last_close, rsi_14, ema_12, ema_26, macd_12_26,
                macd_signal_9, macd_histogram, calculated_at
            ) VALUES (
                'BINANCE_SPOT', 'BTCUSDT', '1m', 'READY', 100,
                '2026-01-01T00:01:00Z', '65000', '55', '64990',
                '64980', '10', '9', '1', '2026-01-01T00:02:00Z'
            )"""
        )
        connection.commit()
        assert migrate_database(connection) == 16
        row = connection.execute(
            "SELECT * FROM market_analysis_latest WHERE symbol='BTCUSDT'"
        ).fetchone()
        assert row["last_close"] == "65000"
        assert row["rsi_14"] == "55"
        assert row["ema_50"] is None
        assert row["ema_200"] is None
        assert row["atr_14"] is None
        assert row["di_plus_14"] is None
        assert row["di_minus_14"] is None
        assert row["dx_14"] is None
        assert row["adx_14"] is None
        assert row["bollinger_middle_20"] is None
        assert row["bollinger_upper_20_2"] is None
        assert row["bollinger_lower_20_2"] is None
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 16
    finally:
        connection.close()

def test_v13_database_migrates_to_v14_additively(tmp_path):
    connection = sqlite3.connect(tmp_path / "legacy-v13.sqlite3")
    connection.row_factory = sqlite3.Row
    try:
        assert migrate_database(connection, migrations=MIGRATIONS[:-3]) == 13
        connection.execute(
            """INSERT INTO market_analysis_latest (
                provider, symbol, interval, status, bar_count, last_closed_at,
                last_close, rsi_14, ema_12, ema_26, macd_12_26,
                macd_signal_9, macd_histogram, calculated_at
            ) VALUES (
                'BINANCE_SPOT', 'BTCUSDT', '1m', 'READY', 100,
                '2026-01-01T00:01:00Z', '65000', '55', '64990',
                '64980', '10', '9', '1', '2026-01-01T00:02:00Z'
            )"""
        )
        connection.commit()
        assert migrate_database(connection) == 16
        row = connection.execute("SELECT * FROM market_analysis_latest").fetchone()
        assert row["last_close"] == "65000"
        assert row["atr_percent"] is None
        assert row["bollinger_bandwidth_percent"] is None
        assert row["directional_structure"] is None
        assert row["directional_pressure"] is None
    finally:
        connection.close()


def test_v10_database_migrates_to_v13_and_preserves_adx_fields(tmp_path):
    connection = sqlite3.connect(tmp_path / "legacy-v10.sqlite3")
    connection.row_factory = sqlite3.Row
    try:
        assert migrate_database(connection, migrations=MIGRATIONS[:-6]) == 10
        connection.execute(
            """INSERT INTO market_analysis_latest (
                provider, symbol, interval, status, bar_count, last_closed_at,
                last_close, rsi_14, ema_12, ema_26, macd_12_26,
                macd_signal_9, macd_histogram, calculated_at,
                di_plus_14, di_minus_14, dx_14, adx_14
            ) VALUES (
                'BINANCE_SPOT', 'BTCUSDT', '1m', 'READY', 100,
                '2026-01-01T00:01:00Z', '65000', '55', '64990',
                '64980', '10', '9', '1', '2026-01-01T00:02:00Z',
                '22.5', '8.5', '45', '31.25'
            )"""
        )
        connection.commit()
        assert migrate_database(connection) == 16
        row = connection.execute(
            "SELECT * FROM market_analysis_latest WHERE symbol='BTCUSDT'"
        ).fetchone()
        assert row["di_plus_14"] == "22.5"
        assert row["di_minus_14"] == "8.5"
        assert row["dx_14"] == "45"
        assert row["adx_14"] == "31.25"
        assert row["bollinger_middle_20"] is None
        assert row["bollinger_upper_20_2"] is None
        assert row["bollinger_lower_20_2"] is None
    finally:
        connection.close()




def test_v14_database_migrates_to_v16_and_preserves_legacy_rows_without_capture_identity(tmp_path):
    connection = sqlite3.connect(tmp_path / "legacy-v14.sqlite3")
    connection.row_factory = sqlite3.Row
    try:
        assert migrate_database(connection, migrations=MIGRATIONS[:-2]) == 14
        connection.execute(
            """INSERT INTO market_analysis_latest (
                provider, symbol, interval, status, bar_count, last_closed_at,
                last_close, rsi_14, ema_12, ema_26, macd_12_26,
                macd_signal_9, macd_histogram, calculated_at
            ) VALUES (
                'BINANCE_SPOT', 'BTCUSDT', '1m', 'READY', 100,
                '2026-01-01T00:01:00Z', '65000', '55', '64990',
                '64980', '10', '9', '1', '2026-01-01T00:02:00Z'
            )"""
        )
        connection.commit()
        assert migrate_database(connection) == 16
        row = connection.execute("SELECT * FROM market_analysis_latest").fetchone()
        assert row["last_close"] == "65000"
        assert row["capture_id"] is None
        assert row["captured_at"] is None
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 16
    finally:
        connection.close()



def test_v15_market_rules_migrate_to_v16_without_fabricating_new_filter_values(tmp_path):
    connection = sqlite3.connect(tmp_path / "legacy-v15.sqlite3")
    connection.row_factory = sqlite3.Row
    try:
        assert migrate_database(connection, migrations=MIGRATIONS[:-1]) == 15
        connection.execute(
            """INSERT INTO paper_local_market_rules (
                rule_id, symbol, quote_currency, base_asset, version, provider,
                source_reference, captured_at, tick_size, min_price, max_price,
                step_size, min_quantity, max_quantity, min_notional,
                validation_status, status, created_at
            ) VALUES (
                'legacy-rule', 'BTCUSDT', 'USDT', 'BTC', 1, 'BINANCE_SPOT',
                'exchangeInfo:BTCUSDT', '2026-12-11T00:00:00Z', '0.01', '0.01',
                '0', '0.00001', '0.00001', '9000', '5',
                'PENDING', 'DRAFT', '2026-12-11T00:00:00Z'
            )"""
        )
        connection.commit()
        assert migrate_database(connection) == 16
        row = connection.execute(
            "SELECT * FROM paper_local_market_rules WHERE rule_id='legacy-rule'"
        ).fetchone()
        assert row["filter_contract_version"] is None
        assert row["market_lot_step_size"] is None
        assert row["market_lot_min_quantity"] is None
        assert row["market_lot_max_quantity"] is None
        assert row["notional_filter_type"] is None
        assert row["notional_max"] is None
        assert row["notional_apply_min_to_market"] is None
        assert row["notional_apply_max_to_market"] is None
        assert row["notional_avg_price_mins"] is None
        assert row["percent_price_by_side_bid_multiplier_up"] is None
        assert row["percent_price_by_side_bid_multiplier_down"] is None
        assert row["percent_price_by_side_ask_multiplier_up"] is None
        assert row["percent_price_by_side_ask_multiplier_down"] is None
        assert row["percent_price_by_side_avg_price_mins"] is None
    finally:
        connection.close()
