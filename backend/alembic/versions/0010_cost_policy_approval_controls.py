"""Make paper cost policy approvals auditable and immutable.

Revision ID: 0010_cost_policy_approval_controls
Revises: 0009_paper_cost_policies
"""
from alembic import op
import sqlalchemy as sa


revision = "0010_cost_policy_approval_controls"
down_revision = "0009_paper_cost_policies"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "paper_cost_policies",
        sa.Column("approved_by", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "paper_cost_policies",
        sa.Column("approval_reason", sa.String(length=500), nullable=True),
    )
    op.drop_constraint(
        "ck_paper_cost_policies_approval_timestamp",
        "paper_cost_policies",
        type_="check",
    )
    op.create_check_constraint(
        "ck_paper_cost_policies_approval_audit",
        "paper_cost_policies",
        "(status = 'DRAFT' AND approved_at IS NULL AND approved_by IS NULL AND approval_reason IS NULL) OR "
        "(status IN ('APPROVED', 'RETIRED') AND approved_at IS NOT NULL "
        "AND approved_by IS NOT NULL AND length(trim(approved_by)) > 0 "
        "AND approval_reason IS NOT NULL AND length(trim(approval_reason)) > 0)",
    )
    op.create_index(
        "uq_paper_cost_policies_one_approved_per_market",
        "paper_cost_policies",
        ["symbol", "quote_currency"],
        unique=True,
        sqlite_where=sa.text("status = 'APPROVED'"),
        postgresql_where=sa.text("status = 'APPROVED'"),
    )

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_paper_cost_policies_immutable_update
            BEFORE UPDATE ON paper_cost_policies
            WHEN NOT (
                (
                    OLD.status = 'DRAFT' AND NEW.status = 'APPROVED'
                    AND NEW.id = OLD.id
                    AND NEW.symbol = OLD.symbol
                    AND NEW.quote_currency = OLD.quote_currency
                    AND NEW.version = OLD.version
                    AND NEW.fee_rate = OLD.fee_rate
                    AND NEW.slippage_buffer_rate = OLD.slippage_buffer_rate
                    AND NEW.created_at = OLD.created_at
                    AND NEW.approved_at IS NOT NULL
                    AND NEW.approved_by IS NOT NULL
                    AND length(trim(NEW.approved_by)) > 0
                    AND NEW.approval_reason IS NOT NULL
                    AND length(trim(NEW.approval_reason)) > 0
                )
                OR
                (
                    OLD.status = 'APPROVED' AND NEW.status = 'RETIRED'
                    AND NEW.id = OLD.id
                    AND NEW.symbol = OLD.symbol
                    AND NEW.quote_currency = OLD.quote_currency
                    AND NEW.version = OLD.version
                    AND NEW.fee_rate = OLD.fee_rate
                    AND NEW.slippage_buffer_rate = OLD.slippage_buffer_rate
                    AND NEW.created_at = OLD.created_at
                    AND NEW.approved_at = OLD.approved_at
                    AND NEW.approved_by = OLD.approved_by
                    AND NEW.approval_reason = OLD.approval_reason
                )
            )
            BEGIN
                SELECT RAISE(ABORT, 'paper cost policies are immutable outside approval transitions');
            END;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_cost_policies_immutable_delete
            BEFORE DELETE ON paper_cost_policies
            BEGIN
                SELECT RAISE(ABORT, 'paper cost policies cannot be deleted');
            END;
        """)
    elif bind.dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION prevent_paper_cost_policy_mutation()
            RETURNS trigger AS $$
            BEGIN
                IF TG_OP = 'DELETE' THEN
                    RAISE EXCEPTION 'paper cost policies cannot be deleted';
                END IF;

                IF OLD.status = 'DRAFT' AND NEW.status = 'APPROVED'
                   AND NEW.id IS NOT DISTINCT FROM OLD.id
                   AND NEW.symbol IS NOT DISTINCT FROM OLD.symbol
                   AND NEW.quote_currency IS NOT DISTINCT FROM OLD.quote_currency
                   AND NEW.version IS NOT DISTINCT FROM OLD.version
                   AND NEW.fee_rate IS NOT DISTINCT FROM OLD.fee_rate
                   AND NEW.slippage_buffer_rate IS NOT DISTINCT FROM OLD.slippage_buffer_rate
                   AND NEW.created_at IS NOT DISTINCT FROM OLD.created_at
                   AND NEW.approved_at IS NOT NULL
                   AND NEW.approved_by IS NOT NULL AND length(trim(NEW.approved_by)) > 0
                   AND NEW.approval_reason IS NOT NULL AND length(trim(NEW.approval_reason)) > 0
                THEN
                    RETURN NEW;
                END IF;

                IF OLD.status = 'APPROVED' AND NEW.status = 'RETIRED'
                   AND NEW.id IS NOT DISTINCT FROM OLD.id
                   AND NEW.symbol IS NOT DISTINCT FROM OLD.symbol
                   AND NEW.quote_currency IS NOT DISTINCT FROM OLD.quote_currency
                   AND NEW.version IS NOT DISTINCT FROM OLD.version
                   AND NEW.fee_rate IS NOT DISTINCT FROM OLD.fee_rate
                   AND NEW.slippage_buffer_rate IS NOT DISTINCT FROM OLD.slippage_buffer_rate
                   AND NEW.created_at IS NOT DISTINCT FROM OLD.created_at
                   AND NEW.approved_at IS NOT DISTINCT FROM OLD.approved_at
                   AND NEW.approved_by IS NOT DISTINCT FROM OLD.approved_by
                   AND NEW.approval_reason IS NOT DISTINCT FROM OLD.approval_reason
                THEN
                    RETURN NEW;
                END IF;

                RAISE EXCEPTION 'paper cost policies are immutable outside approval transitions';
            END;
            $$ LANGUAGE plpgsql;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_cost_policies_immutable
            BEFORE UPDATE OR DELETE ON paper_cost_policies
            FOR EACH ROW EXECUTE FUNCTION prevent_paper_cost_policy_mutation();
        """)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_cost_policies_immutable_update")
        op.execute("DROP TRIGGER IF EXISTS trg_paper_cost_policies_immutable_delete")
    elif bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_cost_policies_immutable ON paper_cost_policies")
        op.execute("DROP FUNCTION IF EXISTS prevent_paper_cost_policy_mutation()")

    op.drop_index(
        "uq_paper_cost_policies_one_approved_per_market",
        table_name="paper_cost_policies",
    )
    op.drop_constraint(
        "ck_paper_cost_policies_approval_audit",
        "paper_cost_policies",
        type_="check",
    )
    op.create_check_constraint(
        "ck_paper_cost_policies_approval_timestamp",
        "paper_cost_policies",
        "(status = 'DRAFT' AND approved_at IS NULL) OR "
        "(status IN ('APPROVED', 'RETIRED') AND approved_at IS NOT NULL)",
    )
    op.drop_column("paper_cost_policies", "approval_reason")
    op.drop_column("paper_cost_policies", "approved_by")
