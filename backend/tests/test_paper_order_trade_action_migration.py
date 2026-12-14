from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import DBAPIError


def test_paper_order_trade_action_migration_preserves_legacy_and_guards_new_rows(tmp_path):
    database_url = f"sqlite:///{tmp_path / 'paper-order-trade-action.sqlite3'}"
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
        migrate("0024_paper_rule_asset_identity")
        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO portfolios (id, singleton_key, currency, initial_balance, created_at)
                VALUES ('portfolio-legacy', 1, 'USDT', 1000, :now)
            """), {"now": now})
            connection.execute(text("""
                INSERT INTO paper_orders (
                    id, portfolio_id, symbol, side, order_type, quantity,
                    limit_price, stop_price, status, idempotency_key, created_at
                ) VALUES (
                    'legacy-order', 'portfolio-legacy', 'BTCUSDT', 'LONG',
                    'MARKET', 0.001, NULL, 60000, 'AWAITING_PRICE',
                    'legacy-order-key', :now
                )
            """), {"now": now})

        migrate("head")
        columns = {column["name"] for column in inspect(engine).get_columns("paper_orders")}
        assert "trade_action" in columns
        with engine.connect() as connection:
            assert connection.scalar(text(
                "SELECT trade_action FROM paper_orders WHERE id = 'legacy-order'"
            )) is None

        with pytest.raises(DBAPIError):
            with engine.begin() as connection:
                connection.execute(text("""
                    INSERT INTO paper_orders (
                        id, portfolio_id, symbol, side, trade_action, order_type,
                        quantity, limit_price, stop_price, status, idempotency_key, created_at
                    ) VALUES (
                        'missing-action', 'portfolio-legacy', 'ETHUSDT', 'LONG', NULL,
                        'MARKET', 0.01, NULL, 3000, 'AWAITING_PRICE',
                        'missing-action-key', :now
                    )
                """), {"now": now})

        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO paper_orders (
                    id, portfolio_id, symbol, side, trade_action, order_type,
                    quantity, limit_price, stop_price, status, idempotency_key, created_at
                ) VALUES (
                    'new-order', 'portfolio-legacy', 'ETHUSDT', 'LONG', 'BUY',
                    'MARKET', 0.01, NULL, 3000, 'AWAITING_PRICE',
                    'new-order-key', :now
                )
            """), {"now": now})

        with pytest.raises(DBAPIError):
            with engine.begin() as connection:
                connection.execute(text(
                    "UPDATE paper_orders SET trade_action = 'SELL' WHERE id = 'new-order'"
                ))

        migrate("0024_paper_rule_asset_identity", downgrade=True)
        columns_after = {column["name"] for column in inspect(engine).get_columns("paper_orders")}
        assert "trade_action" not in columns_after
        with engine.connect() as connection:
            assert connection.scalar(text(
                "SELECT COUNT(*) FROM paper_orders WHERE id = 'legacy-order'"
            )) == 1
    finally:
        engine.dispose()
