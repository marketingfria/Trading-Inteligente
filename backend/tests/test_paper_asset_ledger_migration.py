from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import DBAPIError


def test_paper_asset_ledger_foundation_preserves_legacy_and_guards_settlement(tmp_path):
    database_url = f"sqlite:///{tmp_path / 'paper-asset-ledger.sqlite3'}"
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

    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    portfolio_id = str(uuid4())
    legacy_order_id = str(uuid4())
    legacy_event_id = str(uuid4())
    legacy_fill_id = str(uuid4())

    try:
        migrate("0027_eval_append_only")
        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO portfolios (id, singleton_key, currency, initial_balance, created_at)
                VALUES (:id, 1, 'USDT', 1000, :now)
            """), {"id": portfolio_id, "now": now})
            connection.execute(text("""
                INSERT INTO paper_orders (
                    id, portfolio_id, symbol, side, trade_action, order_type,
                    quantity, limit_price, stop_price, status, idempotency_key, created_at
                ) VALUES (
                    :id, :portfolio, 'BTCUSDT', 'LONG', 'BUY', 'LIMIT',
                    0.001, 1000, 900, 'AWAITING_PRICE', 'legacy-order-key', :now
                )
            """), {"id": legacy_order_id, "portfolio": portfolio_id, "now": now})
            connection.execute(text("""
                INSERT INTO paper_execution_events (
                    id, order_id, event_type, from_status, to_status,
                    idempotency_key, payload, created_at
                ) VALUES (
                    :id, :order, 'PARTIALLY_FILLED', 'OPEN', 'PARTIALLY_FILLED',
                    'legacy-event-key', '{}', :now
                )
            """), {"id": legacy_event_id, "order": legacy_order_id, "now": now})
            connection.execute(text("""
                INSERT INTO paper_fills (
                    id, order_id, execution_event_id, source_quote_id, fill_sequence,
                    quantity, price, quote_quantity, fee_amount, fee_currency,
                    idempotency_key, executed_at, created_at
                ) VALUES (
                    :id, :order, :event, NULL, 1, 0.001, 1000, 1, 0.01, 'USDT',
                    'legacy-fill-key', :now, :now
                )
            """), {
                "id": legacy_fill_id, "order": legacy_order_id,
                "event": legacy_event_id, "now": now,
            })

        migrate("head")
        tables = set(inspect(engine).get_table_names())
        assert "paper_asset_movements" in tables
        with engine.connect() as connection:
            legacy = connection.execute(text("""
                SELECT symbol, side, trade_action, base_asset, quote_asset,
                       trading_rule_id, trading_rule_version
                FROM paper_fills WHERE id = :id
            """), {"id": legacy_fill_id}).one()
            assert tuple(legacy) == (None, None, None, None, None, None, None)

        # New rows cannot create a fill without complete frozen identity.
        with pytest.raises(DBAPIError):
            with engine.begin() as connection:
                connection.execute(text("""
                    INSERT INTO paper_fills (
                        id, order_id, execution_event_id, source_quote_id, fill_sequence,
                        quantity, price, quote_quantity, fee_amount, fee_currency,
                        idempotency_key, executed_at, created_at
                    ) VALUES (
                        :id, :order, :event, NULL, 2, 0.001, 1000, 1, 0.01, 'USDT',
                        'invalid-new-fill', :now, :now
                    )
                """), {
                    "id": str(uuid4()), "order": legacy_order_id,
                    "event": legacy_event_id, "now": now,
                })

        # A schema-only rollback preserves legacy fills because they have no
        # inferred asset identity or settlement records.
        migrate("0027_eval_append_only", downgrade=True)
        with engine.connect() as connection:
            assert connection.scalar(text(
                "SELECT COUNT(*) FROM paper_fills WHERE id = :id"
            ), {"id": legacy_fill_id}) == 1

        migrate("head")
        order_id, event_id, fill_id, rule_id = (str(uuid4()) for _ in range(4))
        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO paper_orders (
                    id, portfolio_id, symbol, side, trade_action, order_type,
                    quantity, limit_price, stop_price, status, idempotency_key, created_at
                ) VALUES (
                    :id, :portfolio, 'ETHUSDT', 'LONG', 'BUY', 'LIMIT',
                    0.01, 1000, 900, 'AWAITING_PRICE', 'new-order-key', :now
                )
            """), {"id": order_id, "portfolio": portfolio_id, "now": now})
            connection.execute(text("""
                INSERT INTO paper_trading_rules (
                    id, symbol, quote_currency, base_asset, version, provider,
                    source_reference, captured_at, tick_size, min_price, max_price,
                    step_size, min_quantity, max_quantity, min_notional,
                    validation_status, status, created_at, approved_at,
                    approved_by, approval_reason
                ) VALUES (
                    :id, 'ETHUSDT', 'USDT', 'ETH', 1, 'TEST',
                    'test://rule', :now, 0.01, 0.01, 1000000,
                    0.001, 0.001, 100, 5, 'VALIDATED', 'APPROVED',
                    :now, :now, 'test-operator', 'migration test'
                )
            """), {"id": rule_id, "now": now})
            connection.execute(text("""
                INSERT INTO paper_execution_events (
                    id, order_id, event_type, from_status, to_status,
                    idempotency_key, payload, created_at
                ) VALUES (
                    :id, :order, 'PARTIALLY_FILLED', 'OPEN', 'PARTIALLY_FILLED',
                    'new-event-key', '{}', :now
                )
            """), {"id": event_id, "order": order_id, "now": now})
            connection.execute(text("""
                INSERT INTO paper_fills (
                    id, order_id, execution_event_id, source_quote_id, fill_sequence,
                    quantity, price, quote_quantity, fee_amount, fee_currency,
                    symbol, side, trade_action, base_asset, quote_asset,
                    trading_rule_id, trading_rule_version,
                    idempotency_key, executed_at, created_at
                ) VALUES (
                    :id, :order, :event, NULL, 1, 0.01, 1000, 10, 0.01, 'USDT',
                    'ETHUSDT', 'LONG', 'BUY', 'ETH', 'USDT',
                    :rule, 1, 'new-fill-key', :now, :now
                )
            """), {
                "id": fill_id, "order": order_id, "event": event_id,
                "rule": rule_id, "now": now,
            })
            connection.execute(text("""
                INSERT INTO ledger_entries (
                    id, portfolio_id, order_id, fill_id, entry_type, amount,
                    currency, description, idempotency_key, created_at
                ) VALUES (
                    :id, :portfolio, :order, :fill, 'PAPER_BUY_SETTLEMENT',
                    -10.01, 'USDT', 'PAPER BUY settlement', 'new-ledger-key', :now
                )
            """), {
                "id": str(uuid4()), "portfolio": portfolio_id,
                "order": order_id, "fill": fill_id, "now": now,
            })
            connection.execute(text("""
                INSERT INTO paper_asset_movements (
                    id, portfolio_id, order_id, fill_id, asset, amount,
                    movement_type, idempotency_key, created_at
                ) VALUES (
                    :id, :portfolio, :order, :fill, 'ETH', 0.01,
                    'FILL_BUY', 'new-asset-movement-key', :now
                )
            """), {
                "id": str(uuid4()), "portfolio": portfolio_id,
                "order": order_id, "fill": fill_id, "now": now,
            })

        with pytest.raises(RuntimeError, match="identidades de fill o liquidaciones PAPER"):
            migrate("0027_eval_append_only", downgrade=True)
        with engine.connect() as connection:
            assert connection.scalar(text(
                "SELECT COUNT(*) FROM paper_asset_movements WHERE fill_id = :id"
            ), {"id": fill_id}) == 1
            assert connection.scalar(text(
                "SELECT COUNT(*) FROM ledger_entries WHERE fill_id = :id"
            ), {"id": fill_id}) == 1
    finally:
        engine.dispose()
