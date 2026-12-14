"""Persist append-only paper order evaluation decisions.

Revision ID: 0007_paper_order_evaluations
Revises: 0006_market_quotes
"""
from alembic import op
import sqlalchemy as sa

revision = "0007_paper_order_evaluations"
down_revision = "0006_market_quotes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "paper_order_evaluations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "order_id",
            sa.String(36),
            sa.ForeignKey("paper_orders.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("decision", sa.String(32), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "idempotency_key",
            name="uq_paper_order_evaluations_idempotency_key",
        ),
        sa.CheckConstraint(
            "decision IN ('WAITING_FOR_FEED', 'WAITING_FOR_PRICE', "
            "'LIMIT_NOT_MET', 'BLOCKED_RISK_POLICY', 'CANCELLED')",
            name="ck_paper_order_evaluations_decision",
        ),
    )
    op.create_index(
        "ix_paper_order_evaluations_order_id",
        "paper_order_evaluations",
        ["order_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_paper_order_evaluations_order_id",
        table_name="paper_order_evaluations",
    )
    op.drop_table("paper_order_evaluations")
