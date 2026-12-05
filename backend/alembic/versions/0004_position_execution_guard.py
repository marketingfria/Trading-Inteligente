"""Add atomic position guard fields and audit trail.

Revision ID: 0004_position_execution_guard
Revises: 0003_paper_positions
"""
from alembic import op
import sqlalchemy as sa

revision = "0004_position_execution_guard"
down_revision = "0003_paper_positions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("paper_positions") as batch:
        batch.add_column(sa.Column("stop_price", sa.Numeric(24, 8), nullable=True))
        batch.add_column(sa.Column("idempotency_key", sa.String(128), nullable=True))
        batch.add_column(sa.Column("close_idempotency_key", sa.String(128), nullable=True))
        batch.create_unique_constraint("uq_paper_positions_idempotency_key", ["idempotency_key"])
        batch.create_unique_constraint("uq_paper_positions_close_idempotency_key", ["close_idempotency_key"])
    op.create_table(
        "position_audits",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("position_id", sa.String(length=36), sa.ForeignKey("paper_positions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_position_audits_idempotency_key"),
        sa.CheckConstraint("action IN ('OPEN', 'CLOSE')", name="ck_position_audits_action"),
    )
    op.create_index("ix_position_audits_position_id", "position_audits", ["position_id"])


def downgrade() -> None:
    op.drop_index("ix_position_audits_position_id", table_name="position_audits")
    op.drop_table("position_audits")
    with op.batch_alter_table("paper_positions") as batch:
        batch.drop_constraint("uq_paper_positions_close_idempotency_key", type_="unique")
        batch.drop_constraint("uq_paper_positions_idempotency_key", type_="unique")
        batch.drop_column("close_idempotency_key")
        batch.drop_column("idempotency_key")
        batch.drop_column("stop_price")
