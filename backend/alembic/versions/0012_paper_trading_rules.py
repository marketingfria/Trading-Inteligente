"""Create immutable versioned Spot market rules for paper trading.

Revision ID: 0012_paper_trading_rules
Revises: 0011_reservation_cost_snapshot
"""
from alembic import op
import sqlalchemy as sa


revision = "0012_paper_trading_rules"
down_revision = "0011_reservation_cost_snapshot"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "paper_trading_rules",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("quote_currency", sa.String(length=8), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("source_reference", sa.String(length=500), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tick_size", sa.Numeric(24, 8), nullable=False),
        sa.Column("step_size", sa.Numeric(24, 8), nullable=False),
        sa.Column("min_quantity", sa.Numeric(24, 8), nullable=False),
        sa.Column("max_quantity", sa.Numeric(24, 8), nullable=False),
        sa.Column("min_notional", sa.Numeric(24, 8), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="DRAFT", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by", sa.String(length=128), nullable=True),
        sa.Column("approval_reason", sa.String(length=500), nullable=True),
        sa.UniqueConstraint(
            "symbol", "quote_currency", "version",
            name="uq_paper_trading_rules_market_version",
        ),
        sa.CheckConstraint("version > 0", name="ck_paper_trading_rules_version_positive"),
        sa.CheckConstraint("tick_size > 0", name="ck_paper_trading_rules_tick_positive"),
        sa.CheckConstraint("step_size > 0", name="ck_paper_trading_rules_step_positive"),
        sa.CheckConstraint("min_quantity > 0", name="ck_paper_trading_rules_min_quantity_positive"),
        sa.CheckConstraint("max_quantity >= min_quantity", name="ck_paper_trading_rules_quantity_range"),
        sa.CheckConstraint("min_notional > 0", name="ck_paper_trading_rules_min_notional_positive"),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'APPROVED', 'RETIRED')",
            name="ck_paper_trading_rules_status",
        ),
        sa.CheckConstraint(
            "(status = 'DRAFT' AND approved_at IS NULL AND approved_by IS NULL AND approval_reason IS NULL) OR "
            "(status IN ('APPROVED', 'RETIRED') AND approved_at IS NOT NULL "
            "AND approved_by IS NOT NULL AND length(trim(approved_by)) > 0 "
            "AND approval_reason IS NOT NULL AND length(trim(approval_reason)) > 0)",
            name="ck_paper_trading_rules_approval_audit",
        ),
    )
    op.create_index(
        "uq_paper_trading_rules_one_approved_per_market",
        "paper_trading_rules",
        ["symbol", "quote_currency"],
        unique=True,
        sqlite_where=sa.text("status = 'APPROVED'"),
        postgresql_where=sa.text("status = 'APPROVED'"),
    )

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_immutable_update
            BEFORE UPDATE ON paper_trading_rules
            WHEN NOT (
                (
                    OLD.status = 'DRAFT' AND NEW.status = 'APPROVED'
                    AND NEW.id = OLD.id
                    AND NEW.symbol = OLD.symbol
                    AND NEW.quote_currency = OLD.quote_currency
                    AND NEW.version = OLD.version
                    AND NEW.provider = OLD.provider
                    AND NEW.source_reference = OLD.source_reference
                    AND NEW.captured_at = OLD.captured_at
                    AND NEW.tick_size = OLD.tick_size
                    AND NEW.step_size = OLD.step_size
                    AND NEW.min_quantity = OLD.min_quantity
                    AND NEW.max_quantity = OLD.max_quantity
                    AND NEW.min_notional = OLD.min_notional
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
                    AND NEW.provider = OLD.provider
                    AND NEW.source_reference = OLD.source_reference
                    AND NEW.captured_at = OLD.captured_at
                    AND NEW.tick_size = OLD.tick_size
                    AND NEW.step_size = OLD.step_size
                    AND NEW.min_quantity = OLD.min_quantity
                    AND NEW.max_quantity = OLD.max_quantity
                    AND NEW.min_notional = OLD.min_notional
                    AND NEW.created_at = OLD.created_at
                    AND NEW.approved_at = OLD.approved_at
                    AND NEW.approved_by = OLD.approved_by
                    AND NEW.approval_reason = OLD.approval_reason
                )
            )
            BEGIN
                SELECT RAISE(ABORT, 'paper trading rules are immutable outside approval transitions');
            END;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_immutable_delete
            BEFORE DELETE ON paper_trading_rules
            BEGIN
                SELECT RAISE(ABORT, 'paper trading rules cannot be deleted');
            END;
        """)
    elif bind.dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION prevent_paper_trading_rule_mutation()
            RETURNS trigger AS $fn$
            BEGIN
                IF TG_OP = 'DELETE' THEN
                    RAISE EXCEPTION 'paper trading rules cannot be deleted';
                END IF;

                IF OLD.status = 'DRAFT' AND NEW.status = 'APPROVED'
                   AND NEW.id IS NOT DISTINCT FROM OLD.id
                   AND NEW.symbol IS NOT DISTINCT FROM OLD.symbol
                   AND NEW.quote_currency IS NOT DISTINCT FROM OLD.quote_currency
                   AND NEW.version IS NOT DISTINCT FROM OLD.version
                   AND NEW.provider IS NOT DISTINCT FROM OLD.provider
                   AND NEW.source_reference IS NOT DISTINCT FROM OLD.source_reference
                   AND NEW.captured_at IS NOT DISTINCT FROM OLD.captured_at
                   AND NEW.tick_size IS NOT DISTINCT FROM OLD.tick_size
                   AND NEW.step_size IS NOT DISTINCT FROM OLD.step_size
                   AND NEW.min_quantity IS NOT DISTINCT FROM OLD.min_quantity
                   AND NEW.max_quantity IS NOT DISTINCT FROM OLD.max_quantity
                   AND NEW.min_notional IS NOT DISTINCT FROM OLD.min_notional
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
                   AND NEW.provider IS NOT DISTINCT FROM OLD.provider
                   AND NEW.source_reference IS NOT DISTINCT FROM OLD.source_reference
                   AND NEW.captured_at IS NOT DISTINCT FROM OLD.captured_at
                   AND NEW.tick_size IS NOT DISTINCT FROM OLD.tick_size
                   AND NEW.step_size IS NOT DISTINCT FROM OLD.step_size
                   AND NEW.min_quantity IS NOT DISTINCT FROM OLD.min_quantity
                   AND NEW.max_quantity IS NOT DISTINCT FROM OLD.max_quantity
                   AND NEW.min_notional IS NOT DISTINCT FROM OLD.min_notional
                   AND NEW.created_at IS NOT DISTINCT FROM OLD.created_at
                   AND NEW.approved_at IS NOT DISTINCT FROM OLD.approved_at
                   AND NEW.approved_by IS NOT DISTINCT FROM OLD.approved_by
                   AND NEW.approval_reason IS NOT DISTINCT FROM OLD.approval_reason
                THEN
                    RETURN NEW;
                END IF;

                RAISE EXCEPTION 'paper trading rules are immutable outside approval transitions';
            END;
            $fn$ LANGUAGE plpgsql;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_immutable
            BEFORE UPDATE OR DELETE ON paper_trading_rules
            FOR EACH ROW EXECUTE FUNCTION prevent_paper_trading_rule_mutation();
        """)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_immutable_update")
        op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_immutable_delete")
    elif bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_immutable ON paper_trading_rules")
        op.execute("DROP FUNCTION IF EXISTS prevent_paper_trading_rule_mutation()")

    op.drop_index(
        "uq_paper_trading_rules_one_approved_per_market",
        table_name="paper_trading_rules",
    )
    op.drop_table("paper_trading_rules")
