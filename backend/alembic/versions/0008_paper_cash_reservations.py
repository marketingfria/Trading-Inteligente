"""Add paper cash reservation foundation.

Revision ID: 0008_paper_cash_reservations
Revises: 0007_paper_order_evaluations
"""
from alembic import op
import sqlalchemy as sa

revision = "0008_paper_cash_reservations"
down_revision = "0007_paper_order_evaluations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "paper_cash_reservations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "portfolio_id",
            sa.String(36),
            sa.ForeignKey("portfolios.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "order_id",
            sa.String(36),
            sa.ForeignKey("paper_orders.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(24, 8), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("order_id", name="uq_paper_cash_reservations_order_id"),
        sa.UniqueConstraint(
            "idempotency_key", name="uq_paper_cash_reservations_idempotency_key"
        ),
        sa.CheckConstraint(
            "amount > 0", name="ck_paper_cash_reservations_amount_positive"
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'RELEASED', 'CONSUMED')",
            name="ck_paper_cash_reservations_status",
        ),
        sa.CheckConstraint(
            "(status = 'ACTIVE' AND resolved_at IS NULL) OR "
            "(status IN ('RELEASED', 'CONSUMED') AND resolved_at IS NOT NULL)",
            name="ck_paper_cash_reservations_resolution",
        ),
    )
    op.create_index(
        "ix_paper_cash_reservations_portfolio_id",
        "paper_cash_reservations",
        ["portfolio_id"],
    )
    op.create_index(
        "ix_paper_cash_reservations_status",
        "paper_cash_reservations",
        ["status"],
    )


def downgrade() -> None:
    op.drop_index("ix_paper_cash_reservations_status", table_name="paper_cash_reservations")
    op.drop_index("ix_paper_cash_reservations_portfolio_id", table_name="paper_cash_reservations")
    op.drop_table("paper_cash_reservations")
