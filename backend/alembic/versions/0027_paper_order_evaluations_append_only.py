"""Protect paper order evaluation history from mutation.

Revision ID: 0027_paper_order_evaluations_append_only
Revises: 0026_paper_rule_price_bounds
"""
from alembic import op


revision = "0027_paper_order_evaluations_append_only"
down_revision = "0026_paper_rule_price_bounds"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_paper_order_evaluations_immutable_update
            BEFORE UPDATE ON paper_order_evaluations
            BEGIN
                SELECT RAISE(ABORT, 'paper order evaluations are immutable');
            END;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_order_evaluations_immutable_delete
            BEFORE DELETE ON paper_order_evaluations
            BEGIN
                SELECT RAISE(ABORT, 'paper order evaluations are immutable');
            END;
        """)
    elif bind.dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_paper_order_evaluation_mutation()
            RETURNS trigger AS $fn$
            BEGIN
                RAISE EXCEPTION 'paper order evaluations are immutable';
            END;
            $fn$ LANGUAGE plpgsql;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_order_evaluations_immutable
            BEFORE UPDATE OR DELETE ON paper_order_evaluations
            FOR EACH ROW EXECUTE FUNCTION reject_paper_order_evaluation_mutation();
        """)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_order_evaluations_immutable_update")
        op.execute("DROP TRIGGER IF EXISTS trg_paper_order_evaluations_immutable_delete")
    elif bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_order_evaluations_immutable ON paper_order_evaluations")
        op.execute("DROP FUNCTION IF EXISTS reject_paper_order_evaluation_mutation()")
