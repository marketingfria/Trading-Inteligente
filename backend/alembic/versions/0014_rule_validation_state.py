"""Persist explicit validation readiness for immutable market-rule approvals.

Revision ID: 0014_rule_validation_state
Revises: 0013_resv_market_rules
"""
from alembic import op
import sqlalchemy as sa

revision = "0014_rule_validation_state"
down_revision = "0013_resv_market_rules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "paper_trading_rules",
        sa.Column("validation_status", sa.String(length=16), nullable=False, server_default="PENDING"),
    )

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        # Use triggers rather than batch table recreation: SQLite batch mode
        # drops the pre-existing immutability triggers attached to this table.
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_validation_check_insert
            BEFORE INSERT ON paper_trading_rules
            WHEN NEW.validation_status NOT IN ('PENDING', 'VALIDATED')
            BEGIN
                SELECT RAISE(ABORT, 'invalid paper trading rule validation status');
            END;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_validation_check_update
            BEFORE UPDATE OF validation_status ON paper_trading_rules
            WHEN NEW.validation_status NOT IN ('PENDING', 'VALIDATED')
            BEGIN
                SELECT RAISE(ABORT, 'invalid paper trading rule validation status');
            END;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_validation_immutable
            BEFORE UPDATE ON paper_trading_rules
            WHEN NEW.validation_status != OLD.validation_status
            BEGIN
                SELECT RAISE(ABORT, 'paper trading rule validation state is immutable');
            END;
        """)
    elif bind.dialect.name == "postgresql":
        op.create_check_constraint(
            "ck_paper_trading_rules_validation_status",
            "paper_trading_rules",
            "validation_status IN ('PENDING', 'VALIDATED')",
        )
        op.execute("""
            CREATE FUNCTION prevent_paper_trading_rule_validation_mutation()
            RETURNS trigger AS $fn$
            BEGIN
                IF NEW.validation_status IS DISTINCT FROM OLD.validation_status THEN
                    RAISE EXCEPTION 'paper trading rule validation state is immutable';
                END IF;
                RETURN NEW;
            END;
            $fn$ LANGUAGE plpgsql;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_validation_immutable
            BEFORE UPDATE ON paper_trading_rules
            FOR EACH ROW EXECUTE FUNCTION prevent_paper_trading_rule_validation_mutation();
        """)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_validation_immutable")
        op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_validation_check_update")
        op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_validation_check_insert")
    elif bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_validation_immutable ON paper_trading_rules")
        op.execute("DROP FUNCTION IF EXISTS prevent_paper_trading_rule_validation_mutation()")
        op.drop_constraint(
            "ck_paper_trading_rules_validation_status",
            "paper_trading_rules",
            type_="check",
        )
    op.drop_column("paper_trading_rules", "validation_status")
