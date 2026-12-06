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

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_paper_cash_reservations_immutable_update
            BEFORE UPDATE ON paper_cash_reservations
            WHEN NOT (
                OLD.status = 'ACTIVE'
                AND NEW.status IN ('RELEASED', 'CONSUMED')
                AND NEW.resolved_at IS NOT NULL
                AND NEW.id = OLD.id
                AND NEW.portfolio_id = OLD.portfolio_id
                AND NEW.order_id = OLD.order_id
                AND NEW.cost_policy_id IS OLD.cost_policy_id
                AND NEW.cost_policy_version IS OLD.cost_policy_version
                AND NEW.notional IS OLD.notional
                AND NEW.fee_allowance IS OLD.fee_allowance
                AND NEW.slippage_allowance IS OLD.slippage_allowance
                AND NEW.amount = OLD.amount
                AND NEW.currency = OLD.currency
                AND NEW.idempotency_key = OLD.idempotency_key
                AND NEW.created_at = OLD.created_at
            )
            BEGIN
                SELECT RAISE(ABORT, 'paper cash reservation snapshot is immutable');
            END;
        """)
    elif bind.dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION prevent_paper_cash_reservation_mutation()
            RETURNS trigger AS $fn$
            BEGIN
                IF OLD.status = 'ACTIVE'
                   AND NEW.status IN ('RELEASED', 'CONSUMED')
                   AND NEW.resolved_at IS NOT NULL
                   AND NEW.id IS NOT DISTINCT FROM OLD.id
                   AND NEW.portfolio_id IS NOT DISTINCT FROM OLD.portfolio_id
                   AND NEW.order_id IS NOT DISTINCT FROM OLD.order_id
                   AND NEW.cost_policy_id IS NOT DISTINCT FROM OLD.cost_policy_id
                   AND NEW.cost_policy_version IS NOT DISTINCT FROM OLD.cost_policy_version
                   AND NEW.notional IS NOT DISTINCT FROM OLD.notional
                   AND NEW.fee_allowance IS NOT DISTINCT FROM OLD.fee_allowance
                   AND NEW.slippage_allowance IS NOT DISTINCT FROM OLD.slippage_allowance
                   AND NEW.amount IS NOT DISTINCT FROM OLD.amount
                   AND NEW.currency IS NOT DISTINCT FROM OLD.currency
                   AND NEW.idempotency_key IS NOT DISTINCT FROM OLD.idempotency_key
                   AND NEW.created_at IS NOT DISTINCT FROM OLD.created_at
                THEN
                    RETURN NEW;
                END IF;

                RAISE EXCEPTION 'paper cash reservation snapshot is immutable';
            END;
            $fn$ LANGUAGE plpgsql;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_cash_reservations_immutable
            BEFORE UPDATE ON paper_cash_reservations
            FOR EACH ROW EXECUTE FUNCTION prevent_paper_cash_reservation_mutation();
        """)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_cash_reservations_immutable_update")
    elif bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_cash_reservations_immutable ON paper_cash_reservations")
        op.execute("DROP FUNCTION IF EXISTS prevent_paper_cash_reservation_mutation()")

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
