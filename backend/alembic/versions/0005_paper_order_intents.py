"""Add non-executable paper order intents.

Revision ID: 0005_paper_order_intents
Revises: 0004_position_execution_guard
"""
from alembic import op
import sqlalchemy as sa

revision = "0005_paper_order_intents"
down_revision = "0004_position_execution_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "paper_orders",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("portfolio_id", sa.String(36), sa.ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("side", sa.String(8), nullable=False),
        sa.Column("order_type", sa.String(8), nullable=False),
        sa.Column("quantity", sa.Numeric(24, 8), nullable=False),
        sa.Column("limit_price", sa.Numeric(24, 8), nullable=True),
        sa.Column("stop_price", sa.Numeric(24, 8), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("idempotency_key", name="uq_paper_orders_idempotency_key"),
        sa.CheckConstraint("side IN ('LONG', 'SHORT')", name="ck_paper_orders_side"),
        sa.CheckConstraint("order_type IN ('MARKET', 'LIMIT')", name="ck_paper_orders_type"),
        sa.CheckConstraint("status IN ('AWAITING_PRICE', 'CANCELLED')", name="ck_paper_orders_status"),
        sa.CheckConstraint("quantity > 0", name="ck_paper_orders_quantity_positive"),
        sa.CheckConstraint("stop_price > 0", name="ck_paper_orders_stop_positive"),
        sa.CheckConstraint("limit_price IS NULL OR limit_price > 0", name="ck_paper_orders_limit_positive"),
        sa.CheckConstraint(
            "(order_type = 'MARKET' AND limit_price IS NULL) OR "
            "(order_type = 'LIMIT' AND limit_price IS NOT NULL)",
            name="ck_paper_orders_limit_type_consistency",
        ),
    )
    op.create_index("ix_paper_orders_portfolio_id", "paper_orders", ["portfolio_id"])
    op.create_index("ix_paper_orders_status", "paper_orders", ["status"])
    op.create_table(
        "paper_order_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("order_id", sa.String(36), sa.ForeignKey("paper_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_paper_order_events_idempotency_key"),
        sa.CheckConstraint("action IN ('CREATED', 'CANCELLED')", name="ck_paper_order_events_action"),
    )
    op.create_index("ix_paper_order_events_order_id", "paper_order_events", ["order_id"])


def downgrade() -> None:
    op.drop_index("ix_paper_order_events_order_id", table_name="paper_order_events")
    op.drop_table("paper_order_events")
    op.drop_index("ix_paper_orders_status", table_name="paper_orders")
    op.drop_index("ix_paper_orders_portfolio_id", table_name="paper_orders")
    op.drop_table("paper_orders")
