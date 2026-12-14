"""Add explicit BUY/SELL action to PAPER orders without guessing legacy intent.

Revision ID: 0025_paper_order_trade_action
Revises: 0024_paper_rule_asset_identity
"""
from alembic import op
import sqlalchemy as sa


revision = "0025_paper_order_trade_action"
down_revision = "0024_paper_rule_asset_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # NULL is intentionally retained for historical rows: LONG/SHORT does not
    # establish whether the original Spot intent was BUY or SELL.
    op.add_column(
        "paper_orders",
        sa.Column("trade_action", sa.String(length=8), nullable=True),
    )
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_paper_orders_trade_action_insert
            BEFORE INSERT ON paper_orders
            WHEN NEW.trade_action IS NULL OR NEW.trade_action NOT IN ('BUY', 'SELL')
            BEGIN
                SELECT RAISE(ABORT, 'paper order requires explicit BUY or SELL action');
            END;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_orders_trade_action_immutable
            BEFORE UPDATE OF trade_action ON paper_orders
            WHEN NEW.trade_action IS NOT OLD.trade_action
            BEGIN
                SELECT RAISE(ABORT, 'paper order trade action is immutable');
            END;
        """)
    elif bind.dialect.name == "postgresql":
        op.execute("""
            CREATE OR REPLACE FUNCTION guard_paper_order_trade_action()
            RETURNS trigger AS $fn$
            BEGIN
                IF TG_OP = 'INSERT' THEN
                    IF NEW.trade_action IS NULL OR NEW.trade_action NOT IN ('BUY', 'SELL') THEN
                        RAISE EXCEPTION 'paper order requires explicit BUY or SELL action';
                    END IF;
                    RETURN NEW;
                END IF;
                IF NEW.trade_action IS DISTINCT FROM OLD.trade_action THEN
                    RAISE EXCEPTION 'paper order trade action is immutable';
                END IF;
                RETURN NEW;
            END;
            $fn$ LANGUAGE plpgsql;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_orders_trade_action_guard
            BEFORE INSERT OR UPDATE ON paper_orders
            FOR EACH ROW EXECUTE FUNCTION guard_paper_order_trade_action();
        """)
    else:
        raise RuntimeError(f"Unsupported database dialect: {bind.dialect.name}")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_orders_trade_action_immutable")
        op.execute("DROP TRIGGER IF EXISTS trg_paper_orders_trade_action_insert")
    elif bind.dialect.name == "postgresql":
        op.execute(
            "DROP TRIGGER IF EXISTS trg_paper_orders_trade_action_guard ON paper_orders"
        )
        op.execute("DROP FUNCTION IF EXISTS guard_paper_order_trade_action()")
    op.drop_column("paper_orders", "trade_action")
