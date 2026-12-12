from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import DBAPIError


def test_rule_asset_identity_migration_preserves_legacy_rows_and_guards_new_data(
    tmp_path,
):
    database_url = f"sqlite:///{tmp_path / 'rule-asset-identity.sqlite3'}"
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

    captured = datetime(2026, 12, 9, tzinfo=timezone.utc)
    try:
        migrate("0023_paper_lifecycle_projections")
        with engine.begin() as connection:
            # This row represents a historical rule whose base asset was never
            # recorded. Migration must not guess it from the symbol.
            connection.execute(
                text("""
                    INSERT INTO paper_trading_rules (
                        id, symbol, quote_currency, version, provider,
                        source_reference, captured_at, tick_size, step_size,
                        min_quantity, max_quantity, min_notional, status,
                        created_at, approved_at, approved_by, approval_reason,
                        validation_status, percent_price_multiplier_up,
                        percent_price_multiplier_down, percent_price_avg_price_mins
                    ) VALUES (
                        'legacy-rule', 'BTCUSDT', 'USDT', 1, 'LEGACY',
                        'legacy://fixture', :captured, 0.01, 0.001,
                        0.001, 10, 5, 'DRAFT', :captured, NULL, NULL, NULL,
                        'VALIDATED', NULL, NULL, NULL
                    )
                """),
                {"captured": captured},
            )

        migrate("head")
        columns = {column["name"] for column in inspect(engine).get_columns("paper_trading_rules")}
        assert "base_asset" in columns
        with engine.connect() as connection:
            assert connection.scalar(
                text("SELECT base_asset FROM paper_trading_rules WHERE id = 'legacy-rule'")
            ) is None

        with pytest.raises(DBAPIError):
            with engine.begin() as connection:
                connection.execute(
                    text("""
                        INSERT INTO paper_trading_rules (
                            id, symbol, quote_currency, version, provider,
                            source_reference, captured_at, tick_size, step_size,
                            min_quantity, max_quantity, min_notional, status,
                            created_at, approved_at, approved_by, approval_reason,
                            validation_status, base_asset
                        ) VALUES (
                            'missing-base', 'ETHUSDT', 'USDT', 1, 'TEST',
                            'test://missing', :captured, 0.01, 0.001,
                            0.001, 10, 5, 'DRAFT', :captured, NULL, NULL, NULL,
                            'VALIDATED', NULL
                        )
                    """),
                    {"captured": captured},
                )

        with engine.begin() as connection:
            connection.execute(
                text("""
                    INSERT INTO paper_trading_rules (
                        id, symbol, quote_currency, version, provider,
                        source_reference, captured_at, tick_size, step_size,
                        min_quantity, max_quantity, min_notional, status,
                        created_at, approved_at, approved_by, approval_reason,
                        validation_status, base_asset, min_price, max_price
                    ) VALUES (
                        'new-rule', 'ETHUSDT', 'USDT', 1, 'TEST',
                        'test://valid', :captured, 0.01, 0.001,
                        0.001, 10, 5, 'DRAFT', :captured, NULL, NULL, NULL,
                        'VALIDATED', 'ETH', 0.01, 1000000
                    )
                """),
                {"captured": captured},
            )

        with pytest.raises(DBAPIError):
            with engine.begin() as connection:
                connection.execute(
                    text("UPDATE paper_trading_rules SET base_asset = 'WRONG' WHERE id = 'new-rule'")
                )

        migrate("0023_paper_lifecycle_projections", downgrade=True)
        columns_after = {
            column["name"] for column in inspect(engine).get_columns("paper_trading_rules")
        }
        assert "base_asset" not in columns_after
        with engine.connect() as connection:
            assert connection.scalar(
                text("SELECT COUNT(*) FROM paper_trading_rules WHERE id = 'legacy-rule'")
            ) == 1
    finally:
        engine.dispose()
