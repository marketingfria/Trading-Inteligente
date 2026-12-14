from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError


def test_paper_order_evaluation_migration_enforces_append_only_history(tmp_path):
    database_url = f"sqlite:///{tmp_path / 'paper-order-evaluation.sqlite3'}"
    engine = create_engine(database_url)

    @event.listens_for(engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    backend_dir = Path(__file__).resolve().parents[1]
    config_path = backend_dir / "alembic.ini"
    config = Config(str(config_path))
    config.set_main_option("script_location", str(backend_dir / "alembic"))
    config.set_main_option("sqlalchemy.url", database_url)
    now = datetime(2026, 12, 9, tzinfo=timezone.utc)

    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")

        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO portfolios (id, singleton_key, currency, initial_balance, created_at)
                VALUES ('evaluation-portfolio', 1, 'USDT', 1000, :now)
            """), {"now": now})
            connection.execute(text("""
                INSERT INTO paper_orders (
                    id, portfolio_id, symbol, side, trade_action, order_type,
                    quantity, limit_price, stop_price, status, idempotency_key, created_at
                ) VALUES (
                    'evaluation-order', 'evaluation-portfolio', 'BTCUSDT', 'LONG',
                    'BUY', 'MARKET', 0.001, NULL, 64000, 'AWAITING_PRICE',
                    'evaluation-order-key', :now
                )
            """), {"now": now})
            connection.execute(text("""
                INSERT INTO paper_order_evaluations (
                    id, order_id, decision, idempotency_key, payload, created_at
                ) VALUES (
                    'evaluation-record', 'evaluation-order', 'BLOCKED_RISK_POLICY',
                    'evaluation-record-key', '{"decision":"BLOCKED_RISK_POLICY"}', :now
                )
            """), {"now": now})

        with pytest.raises(DBAPIError):
            with engine.begin() as connection:
                connection.execute(text("""
                    UPDATE paper_order_evaluations
                    SET payload = '{"decision":"FILLED"}'
                    WHERE id = 'evaluation-record'
                """))

        with pytest.raises(DBAPIError):
            with engine.begin() as connection:
                connection.execute(text("""
                    DELETE FROM paper_order_evaluations
                    WHERE id = 'evaluation-record'
                """))

        with engine.connect() as connection:
            assert connection.scalar(text("""
                SELECT payload FROM paper_order_evaluations
                WHERE id = 'evaluation-record'
            """)) == '{"decision":"BLOCKED_RISK_POLICY"}'
    finally:
        engine.dispose()
