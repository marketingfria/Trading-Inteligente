"""Persist Binance PERCENT_PRICE parameters without authorizing their use.

Revision ID: 0015_percent_price_rule_parameters
Revises: 0014_rule_validation_state
"""
from alembic import op
import sqlalchemy as sa


revision = "0015_percent_price_rule_parameters"
down_revision = "0014_rule_validation_state"
branch_labels = None
depends_on = None


def _sqlite_validate_percent_price() -> None:
    condition = """
        NOT (
            (NEW.percent_price_multiplier_up IS NULL
             AND NEW.percent_price_multiplier_down IS NULL
             AND NEW.percent_price_avg_price_mins IS NULL)
            OR
            (NEW.percent_price_multiplier_up IS NOT NULL
             AND NEW.percent_price_multiplier_up > 0
             AND NEW.percent_price_multiplier_down IS NOT NULL
             AND NEW.percent_price_multiplier_down > 0
             AND NEW.percent_price_avg_price_mins IS NOT NULL
             AND NEW.percent_price_avg_price_mins >= 0)
        )
    """
    op.execute(f"""
        CREATE TRIGGER trg_paper_trading_rules_percent_price_check_insert
        BEFORE INSERT ON paper_trading_rules
        WHEN {condition}
        BEGIN
            SELECT RAISE(ABORT, 'invalid PERCENT_PRICE rule snapshot');
        END;
    """)
    op.execute(f"""
        CREATE TRIGGER trg_paper_trading_rules_percent_price_check_update
        BEFORE UPDATE ON paper_trading_rules
        WHEN {condition}
        BEGIN
            SELECT RAISE(ABORT, 'invalid PERCENT_PRICE rule snapshot');
        END;
    """)


def upgrade() -> None:
    op.add_column(
        "paper_trading_rules",
        sa.Column("percent_price_multiplier_up", sa.Numeric(24, 8), nullable=True),
    )
    op.add_column(
        "paper_trading_rules",
        sa.Column("percent_price_multiplier_down", sa.Numeric(24, 8), nullable=True),
    )
    op.add_column(
        "paper_trading_rules",
        sa.Column("percent_price_avg_price_mins", sa.Integer(), nullable=True),
    )

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        _sqlite_validate_percent_price()
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_percent_price_immutable
            BEFORE UPDATE ON paper_trading_rules
            WHEN NEW.percent_price_multiplier_up IS NOT OLD.percent_price_multiplier_up
              OR NEW.percent_price_multiplier_down IS NOT OLD.percent_price_multiplier_down
              OR NEW.percent_price_avg_price_mins IS NOT OLD.percent_price_avg_price_mins
            BEGIN
                SELECT RAISE(ABORT, 'paper trading rule PERCENT_PRICE parameters are immutable');
            END;
        """)
    elif bind.dialect.name == "postgresql":
        op.create_check_constraint(
            "ck_paper_trading_rules_percent_price_snapshot",
            "paper_trading_rules",
            "(percent_price_multiplier_up IS NULL AND percent_price_multiplier_down IS NULL "
            "AND percent_price_avg_price_mins IS NULL) OR "
            "(percent_price_multiplier_up IS NOT NULL AND percent_price_multiplier_up > 0 "
            "AND percent_price_multiplier_down IS NOT NULL AND percent_price_multiplier_down > 0 "
            "AND percent_price_avg_price_mins IS NOT NULL AND percent_price_avg_price_mins >= 0)",
        )
        op.execute("""
            CREATE FUNCTION prevent_paper_trading_rule_percent_price_mutation()
            RETURNS trigger AS $fn$
            BEGIN
                IF NEW.percent_price_multiplier_up IS DISTINCT FROM OLD.percent_price_multiplier_up
                   OR NEW.percent_price_multiplier_down IS DISTINCT FROM OLD.percent_price_multiplier_down
                   OR NEW.percent_price_avg_price_mins IS DISTINCT FROM OLD.percent_price_avg_price_mins
                THEN
                    RAISE EXCEPTION 'paper trading rule PERCENT_PRICE parameters are immutable';
                END IF;
                RETURN NEW;
            END;
            $fn$ LANGUAGE plpgsql;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_percent_price_immutable
            BEFORE UPDATE ON paper_trading_rules
            FOR EACH ROW EXECUTE FUNCTION prevent_paper_trading_rule_percent_price_mutation();
        """)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_percent_price_immutable")
        op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_percent_price_check_update")
        op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_percent_price_check_insert")
    elif bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_percent_price_immutable ON paper_trading_rules")
        op.execute("DROP FUNCTION IF EXISTS prevent_paper_trading_rule_percent_price_mutation()")
        op.drop_constraint(
            "ck_paper_trading_rules_percent_price_snapshot",
            "paper_trading_rules",
            type_="check",
        )

    op.drop_column("paper_trading_rules", "percent_price_avg_price_mins")
    op.drop_column("paper_trading_rules", "percent_price_multiplier_down")
    op.drop_column("paper_trading_rules", "percent_price_multiplier_up")
