from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import DBAPIError


def test_price_bounds_migration_preserves_legacy_and_guards_rules_and_reservations(tmp_path):
    database_url = f"sqlite:///{tmp_path / 'paper-price-bounds.sqlite3'}"
    engine = create_engine(database_url)

    @event.listens_for(engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    backend_dir = Path(__file__).resolve().parents[1]
    config_path = backend_dir / "alembic.ini"

    def migrate(revision, *, downgrade=False):
        config = Config(str(config_path))
        config.set_main_option("script_location", str(backend_dir / "alembic"))
        config.set_main_option("sqlalchemy.url", database_url)
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            if downgrade:
                command.downgrade(config, revision)
            else:
                command.upgrade(config, revision)

    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    try:
        migrate("0025_paper_order_trade_action")
        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO paper_trading_rules (
                    id, symbol, quote_currency, base_asset, version, provider,
                    source_reference, captured_at, tick_size, step_size,
                    min_quantity, max_quantity, min_notional, validation_status,
                    status, created_at, approved_at, approved_by, approval_reason,
                    percent_price_multiplier_up, percent_price_multiplier_down,
                    percent_price_avg_price_mins
                ) VALUES (
                    'legacy-rule', 'BTCUSDT', 'USDT', 'BTC', 1, 'LEGACY',
                    'legacy://fixture', :now, 0.01, 0.001, 0.001, 10, 5,
                    'VALIDATED', 'DRAFT', :now, NULL, NULL, NULL, NULL, NULL, NULL
                )
            """), {"now": now})

        migrate("head")
        columns = {column["name"] for column in inspect(engine).get_columns("paper_trading_rules")}
        assert {"min_price", "max_price"}.issubset(columns)
        reservation_columns = {
            column["name"] for column in inspect(engine).get_columns("paper_cash_reservations")
        }
        assert {"min_price", "max_price"}.issubset(reservation_columns)
        with engine.connect() as connection:
            legacy = connection.execute(text(
                "SELECT min_price, max_price FROM paper_trading_rules WHERE id = 'legacy-rule'"
            )).one()
            assert legacy == (None, None)

        with pytest.raises(DBAPIError):
            with engine.begin() as connection:
                connection.execute(text("""
                    INSERT INTO paper_trading_rules (
                        id, symbol, quote_currency, base_asset, version, provider,
                        source_reference, captured_at, tick_size, step_size,
                        min_quantity, max_quantity, min_notional, validation_status,
                        status, created_at, approved_at, approved_by, approval_reason,
                        percent_price_multiplier_up, percent_price_multiplier_down,
                        percent_price_avg_price_mins
                    ) VALUES (
                        'missing-bounds', 'ETHUSDT', 'USDT', 'ETH', 1, 'TEST',
                        'test://missing', :now, 0.01, 0.001, 0.001, 10, 5,
                        'VALIDATED', 'DRAFT', :now, NULL, NULL, NULL, NULL, NULL, NULL
                    )
                """), {"now": now})

        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO paper_trading_rules (
                    id, symbol, quote_currency, base_asset, version, provider,
                    source_reference, captured_at, tick_size, step_size,
                    min_quantity, max_quantity, min_notional, validation_status,
                    status, created_at, approved_at, approved_by, approval_reason,
                    percent_price_multiplier_up, percent_price_multiplier_down,
                    percent_price_avg_price_mins, min_price, max_price
                ) VALUES (
                    'new-rule', 'ETHUSDT', 'USDT', 'ETH', 1, 'TEST',
                    'test://valid', :now, 0.01, 0.001, 0.001, 10, 5,
                    'VALIDATED', 'APPROVED', :now, :now, 'migration-test', 'Approved test rule', NULL, NULL, NULL,
                    0.01, 1000000
                )
            """), {"now": now})
            connection.execute(text("""
                INSERT INTO portfolios (id, singleton_key, currency, initial_balance, created_at)
                VALUES ('portfolio', 1, 'USDT', 1000, :now)
            """), {"now": now})
            connection.execute(text("""
                INSERT INTO paper_orders (
                    id, portfolio_id, symbol, side, trade_action, order_type,
                    quantity, limit_price, stop_price, status, idempotency_key, created_at
                ) VALUES (
                    'order', 'portfolio', 'ETHUSDT', 'LONG', 'BUY', 'LIMIT',
                    0.01, 100, 90, 'AWAITING_PRICE', 'order-key', :now
                )
            """), {"now": now})

        with pytest.raises(DBAPIError):
            with engine.begin() as connection:
                connection.execute(text("""
                    INSERT INTO paper_cash_reservations (
                        id, portfolio_id, order_id, trading_rule_id, trading_rule_version,
                        tick_size, step_size, min_quantity, max_quantity, min_notional,
                        amount, currency, status, idempotency_key, created_at
                    ) VALUES (
                        'missing-reservation-bounds', 'portfolio', 'order', 'new-rule', 1,
                        0.01, 0.001, 0.001, 10, 5, 1, 'USDT', 'ACTIVE',
                        'missing-reservation-bounds-key', :now
                    )
                """), {"now": now})

        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO paper_cash_reservations (
                    id, portfolio_id, order_id, trading_rule_id, trading_rule_version,
                    tick_size, step_size, min_quantity, max_quantity, min_notional,
                    min_price, max_price, amount, currency, status, idempotency_key, created_at
                ) VALUES (
                    'valid-reservation', 'portfolio', 'order', 'new-rule', 1,
                    0.01, 0.001, 0.001, 10, 5, 0.01, 1000000, 1, 'USDT', 'ACTIVE',
                    'valid-reservation-key', :now
                )
            """), {"now": now})

        with pytest.raises(DBAPIError):
            with engine.begin() as connection:
                connection.execute(text("""
                    UPDATE paper_trading_rules SET min_price = 0.02 WHERE id = 'new-rule'
                """))
        with pytest.raises(DBAPIError):
            with engine.begin() as connection:
                connection.execute(text("""
                    UPDATE paper_cash_reservations SET max_price = 2000000
                    WHERE id = 'valid-reservation'
                """))

        migrate("0025_paper_order_trade_action", downgrade=True)
        columns_after = {
            column["name"] for column in inspect(engine).get_columns("paper_trading_rules")
        }
        assert "min_price" not in columns_after
        assert "max_price" not in columns_after
        with engine.connect() as connection:
            assert connection.scalar(text(
                "SELECT COUNT(*) FROM paper_trading_rules WHERE id = 'legacy-rule'"
            )) == 1
    finally:
        engine.dispose()
