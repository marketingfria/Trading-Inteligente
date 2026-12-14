"""Capture and enforce Binance PRICE_FILTER minPrice/maxPrice.

Revision ID: 0026_paper_rule_price_bounds
Revises: 0025_paper_order_trade_action
"""
from alembic import op
import sqlalchemy as sa


revision = "0026_paper_rule_price_bounds"
down_revision = "0025_paper_order_trade_action"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Historical rules and reservations remain NULL; never infer bounds from
    # tickSize, symbol precision, or today's exchangeInfo response.
    op.add_column("paper_trading_rules", sa.Column("min_price", sa.Numeric(24, 8), nullable=True))
    op.add_column("paper_trading_rules", sa.Column("max_price", sa.Numeric(24, 8), nullable=True))
    op.add_column("paper_cash_reservations", sa.Column("min_price", sa.Numeric(24, 8), nullable=True))
    op.add_column("paper_cash_reservations", sa.Column("max_price", sa.Numeric(24, 8), nullable=True))

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_price_bounds_insert
            BEFORE INSERT ON paper_trading_rules
            WHEN NEW.min_price IS NULL OR NEW.max_price IS NULL
              OR NEW.min_price < 0 OR NEW.max_price < 0
              OR (NEW.max_price > 0 AND NEW.min_price > NEW.max_price)
            BEGIN
                SELECT RAISE(ABORT, 'new paper trading rule requires complete PRICE_FILTER bounds');
            END;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_price_bounds_immutable
            BEFORE UPDATE OF min_price, max_price ON paper_trading_rules
            WHEN NEW.min_price IS NOT OLD.min_price OR NEW.max_price IS NOT OLD.max_price
            BEGIN
                SELECT RAISE(ABORT, 'paper trading rule PRICE_FILTER bounds are immutable');
            END;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_cash_reservations_price_bounds_insert
            BEFORE INSERT ON paper_cash_reservations
            WHEN NEW.trading_rule_id IS NOT NULL AND (
                NEW.min_price IS NULL OR NEW.max_price IS NULL
                OR NEW.min_price < 0 OR NEW.max_price < 0
                OR (NEW.max_price > 0 AND NEW.min_price > NEW.max_price)
            )
            BEGIN
                SELECT RAISE(ABORT, 'paper cash reservation requires frozen PRICE_FILTER bounds');
            END;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_cash_reservations_price_bounds_immutable
            BEFORE UPDATE OF min_price, max_price ON paper_cash_reservations
            WHEN NEW.min_price IS NOT OLD.min_price OR NEW.max_price IS NOT OLD.max_price
            BEGIN
                SELECT RAISE(ABORT, 'paper cash reservation PRICE_FILTER bounds are immutable');
            END;
        """)
    elif bind.dialect.name == "postgresql":
        op.execute("""
            CREATE OR REPLACE FUNCTION guard_paper_rule_price_bounds()
            RETURNS trigger AS $fn$
            BEGIN
                IF TG_OP = 'INSERT' THEN
                    IF NEW.min_price IS NULL OR NEW.max_price IS NULL
                       OR NEW.min_price < 0 OR NEW.max_price < 0
                       OR (NEW.max_price > 0 AND NEW.min_price > NEW.max_price)
                    THEN
                        RAISE EXCEPTION 'new paper trading rule requires complete PRICE_FILTER bounds';
                    END IF;
                    RETURN NEW;
                END IF;
                IF NEW.min_price IS DISTINCT FROM OLD.min_price
                   OR NEW.max_price IS DISTINCT FROM OLD.max_price
                THEN
                    RAISE EXCEPTION 'paper trading rule PRICE_FILTER bounds are immutable';
                END IF;
                RETURN NEW;
            END;
            $fn$ LANGUAGE plpgsql;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_price_bounds_guard
            BEFORE INSERT OR UPDATE ON paper_trading_rules
            FOR EACH ROW EXECUTE FUNCTION guard_paper_rule_price_bounds();
        """)
        op.execute("""
            CREATE OR REPLACE FUNCTION guard_paper_reservation_price_bounds()
            RETURNS trigger AS $fn$
            BEGIN
                IF TG_OP = 'INSERT' AND NEW.trading_rule_id IS NOT NULL THEN
                    IF NEW.min_price IS NULL OR NEW.max_price IS NULL
                       OR NEW.min_price < 0 OR NEW.max_price < 0
                       OR (NEW.max_price > 0 AND NEW.min_price > NEW.max_price)
                    THEN
                        RAISE EXCEPTION 'paper cash reservation requires frozen PRICE_FILTER bounds';
                    END IF;
                ELSIF TG_OP = 'UPDATE' AND (
                    NEW.min_price IS DISTINCT FROM OLD.min_price
                    OR NEW.max_price IS DISTINCT FROM OLD.max_price
                ) THEN
                    RAISE EXCEPTION 'paper cash reservation PRICE_FILTER bounds are immutable';
                END IF;
                RETURN NEW;
            END;
            $fn$ LANGUAGE plpgsql;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_cash_reservations_price_bounds_guard
            BEFORE INSERT OR UPDATE ON paper_cash_reservations
            FOR EACH ROW EXECUTE FUNCTION guard_paper_reservation_price_bounds();
        """)
    else:
        raise RuntimeError(f"Unsupported database dialect: {bind.dialect.name}")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        for name in (
            "trg_paper_cash_reservations_price_bounds_immutable",
            "trg_paper_cash_reservations_price_bounds_insert",
            "trg_paper_trading_rules_price_bounds_immutable",
            "trg_paper_trading_rules_price_bounds_insert",
        ):
            op.execute(f"DROP TRIGGER IF EXISTS {name}")
    elif bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_cash_reservations_price_bounds_guard ON paper_cash_reservations")
        op.execute("DROP FUNCTION IF EXISTS guard_paper_reservation_price_bounds()")
        op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_price_bounds_guard ON paper_trading_rules")
        op.execute("DROP FUNCTION IF EXISTS guard_paper_rule_price_bounds()")
    op.drop_column("paper_cash_reservations", "max_price")
    op.drop_column("paper_cash_reservations", "min_price")
    op.drop_column("paper_trading_rules", "max_price")
    op.drop_column("paper_trading_rules", "min_price")
