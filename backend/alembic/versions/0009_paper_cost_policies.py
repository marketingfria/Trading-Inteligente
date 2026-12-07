"""Add versioned paper trading cost policies.

Revision ID: 0009_paper_cost_policies
Revises: 0008_paper_cash_reservations
"""
from alembic import op
import sqlalchemy as sa

revision = "0009_paper_cost_policies"
down_revision = "0008_paper_cash_reservations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "paper_cost_policies",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("quote_currency", sa.String(8), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("fee_rate", sa.Numeric(12, 10), nullable=False),
        sa.Column("slippage_buffer_rate", sa.Numeric(12, 10), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="DRAFT"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "symbol", "version", name="uq_paper_cost_policies_symbol_version"
        ),
        sa.CheckConstraint("version > 0", name="ck_paper_cost_policies_version_positive"),
        sa.CheckConstraint(
            "fee_rate >= 0 AND fee_rate < 1",
            name="ck_paper_cost_policies_fee_rate_range",
        ),
        sa.CheckConstraint(
            "slippage_buffer_rate >= 0 AND slippage_buffer_rate < 1",
            name="ck_paper_cost_policies_slippage_rate_range",
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'APPROVED', 'RETIRED')",
            name="ck_paper_cost_policies_status",
        ),
        sa.CheckConstraint(
            "(status = 'DRAFT' AND approved_at IS NULL) OR "
            "(status IN ('APPROVED', 'RETIRED') AND approved_at IS NOT NULL)",
            name="ck_paper_cost_policies_approval_timestamp",
        ),
    )
    op.create_index(
        "ix_paper_cost_policies_symbol_status",
        "paper_cost_policies",
        ["symbol", "status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_paper_cost_policies_symbol_status", table_name="paper_cost_policies"
    )
    op.drop_table("paper_cost_policies")
