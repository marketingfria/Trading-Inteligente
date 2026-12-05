"""Create persistent paper position exposure registry.

Revision ID: 0003_paper_positions
Revises: 0002_risk_assessments
"""
from alembic import op
import sqlalchemy as sa

revision = "0003_paper_positions"
down_revision = "0002_risk_assessments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "paper_positions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("portfolio_id", sa.String(length=36), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("quantity", sa.Numeric(24, 8), nullable=False),
        sa.Column("entry_price", sa.Numeric(24, 8), nullable=False),
        sa.Column("notional_usdt", sa.Numeric(24, 8), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["portfolio_id"], ["portfolios.id"], ondelete="CASCADE"),
        sa.CheckConstraint("side IN ('LONG', 'SHORT')", name="ck_paper_positions_side"),
        sa.CheckConstraint("status IN ('OPEN', 'CLOSED')", name="ck_paper_positions_status"),
        sa.CheckConstraint("quantity > 0", name="ck_paper_positions_quantity_positive"),
        sa.CheckConstraint("entry_price > 0", name="ck_paper_positions_entry_positive"),
        sa.CheckConstraint("notional_usdt >= 0", name="ck_paper_positions_notional_nonnegative"),
    )
    op.create_index("ix_paper_positions_portfolio_id", "paper_positions", ["portfolio_id"])
    op.create_index("ix_paper_positions_status", "paper_positions", ["status"])


def downgrade() -> None:
    op.drop_index("ix_paper_positions_status", table_name="paper_positions")
    op.drop_index("ix_paper_positions_portfolio_id", table_name="paper_positions")
    op.drop_table("paper_positions")
