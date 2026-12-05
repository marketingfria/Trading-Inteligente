"""Attach immutable cost policy snapshots to paper cash reservations.

Revision ID: 0011_reservation_cost_snapshot
Revises: 0010_cost_policy_approval
"""
from alembic import op
import sqlalchemy as sa


revision = "0011_reservation_cost_snapshot"
down_revision = "0010_cost_policy_approval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("paper_cash_reservations") as batch_op:
        batch_op.add_column(sa.Column("cost_policy_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("cost_policy_version", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("notional", sa.Numeric(24, 8), nullable=True))
        batch_op.add_column(sa.Column("fee_allowance", sa.Numeric(24, 8), nullable=True))
        batch_op.add_column(sa.Column("slippage_allowance", sa.Numeric(24, 8), nullable=True))
        batch_op.create_foreign_key(
            "fk_paper_cash_reservations_cost_policy",
            "paper_cost_policies",
            ["cost_policy_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_check_constraint(
            "ck_paper_cash_reservations_cost_snapshot",
            "(cost_policy_id IS NULL AND cost_policy_version IS NULL AND notional IS NULL "
            "AND fee_allowance IS NULL AND slippage_allowance IS NULL) OR "
            "(cost_policy_id IS NOT NULL AND cost_policy_version IS NOT NULL AND cost_policy_version > 0 "
            "AND notional IS NOT NULL AND notional > 0 AND fee_allowance IS NOT NULL AND fee_allowance >= 0 "
            "AND slippage_allowance IS NOT NULL AND slippage_allowance >= 0 "
            "AND amount = notional + fee_allowance + slippage_allowance)",
        )


def downgrade() -> None:
    with op.batch_alter_table("paper_cash_reservations") as batch_op:
        batch_op.drop_constraint(
            "ck_paper_cash_reservations_cost_snapshot", type_="check"
        )
        batch_op.drop_constraint(
            "fk_paper_cash_reservations_cost_policy", type_="foreignkey"
        )
        batch_op.drop_column("slippage_allowance")
        batch_op.drop_column("fee_allowance")
        batch_op.drop_column("notional")
        batch_op.drop_column("cost_policy_version")
        batch_op.drop_column("cost_policy_id")
