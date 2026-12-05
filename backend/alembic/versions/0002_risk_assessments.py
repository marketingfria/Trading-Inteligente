"""Add append-only risk assessment audit records.

Revision ID: 0002_risk_assessments
Revises: 0001_portfolio_ledger
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_risk_assessments"
down_revision = "0001_portfolio_ledger"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "risk_assessments",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("request_payload", sa.JSON(), nullable=False),
        sa.Column("result_payload", sa.JSON(), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_risk_assessments_created_at", "risk_assessments", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_risk_assessments_created_at", table_name="risk_assessments")
    op.drop_table("risk_assessments")
