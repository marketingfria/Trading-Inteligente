"""Persist evidence and safely permit PERCENT_PRICE PENDING -> VALIDATED.

Revision ID: 0016_pct_price_validation
Revises: 0015_pct_price_rule_params
"""
from alembic import op
import sqlalchemy as sa


revision = "0016_pct_price_validation"
down_revision = "0015_pct_price_rule_params"
branch_labels = None
depends_on = None


def _create_sqlite_guards() -> None:
    op.execute("""
        CREATE TRIGGER trg_percent_price_validation_evidence_insert
        BEFORE INSERT ON percent_price_rule_validations
        WHEN NOT EXISTS (
            SELECT 1 FROM paper_trading_rules r
            WHERE r.id = NEW.rule_id
              AND r.version = NEW.rule_version
              AND r.symbol = NEW.symbol
              AND r.status = 'DRAFT'
              AND r.validation_status = 'PENDING'
              AND r.percent_price_multiplier_up IS NOT NULL
              AND (
                (NEW.source = 'BINANCE_REFERENCE_PRICE' AND NEW.interval_minutes IS NULL)
                OR (NEW.source IN ('BINANCE_AVERAGE_PRICE', 'BINANCE_AGG_TRADES_VWAP')
                    AND r.percent_price_avg_price_mins > 0
                    AND NEW.interval_minutes = r.percent_price_avg_price_mins)
                OR (NEW.source = 'BINANCE_LAST_TRADE'
                    AND r.percent_price_avg_price_mins = 0
                    AND NEW.interval_minutes = 0)
              )
        )
        BEGIN SELECT RAISE(ABORT, 'PERCENT_PRICE validation evidence does not match pending rule'); END;
    """)
    op.execute("""
        CREATE TRIGGER trg_percent_price_validation_evidence_immutable_update
        BEFORE UPDATE ON percent_price_rule_validations
        BEGIN SELECT RAISE(ABORT, 'PERCENT_PRICE validation evidence is immutable'); END;
    """)
    op.execute("""
        CREATE TRIGGER trg_percent_price_validation_evidence_immutable_delete
        BEFORE DELETE ON percent_price_rule_validations
        BEGIN SELECT RAISE(ABORT, 'PERCENT_PRICE validation evidence cannot be deleted'); END;
    """)
    op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_validation_immutable")
    op.execute("""
        CREATE TRIGGER trg_paper_trading_rules_validation_immutable
        BEFORE UPDATE OF validation_status ON paper_trading_rules
        WHEN NOT (
            OLD.validation_status = 'PENDING'
            AND NEW.validation_status = 'VALIDATED'
            AND OLD.status = 'DRAFT' AND NEW.status = 'DRAFT'
            AND NEW.percent_price_multiplier_up IS NOT NULL
            AND EXISTS (
                SELECT 1 FROM percent_price_rule_validations v
                WHERE v.rule_id = NEW.id
                  AND v.rule_version = NEW.version
                  AND v.symbol = NEW.symbol
            )
        )
        BEGIN SELECT RAISE(ABORT, 'paper trading rule validation requires matching evidence'); END;
    """)

    # Replace the original rule immutability trigger so the only new permitted
    # mutation is the evidence-backed validation transition.
    op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_immutable_update")
    same = """
        NEW.id IS OLD.id
        AND NEW.symbol IS OLD.symbol
        AND NEW.quote_currency IS OLD.quote_currency
        AND NEW.version IS OLD.version
        AND NEW.provider IS OLD.provider
        AND NEW.source_reference IS OLD.source_reference
        AND NEW.captured_at IS OLD.captured_at
        AND NEW.tick_size IS OLD.tick_size
        AND NEW.step_size IS OLD.step_size
        AND NEW.min_quantity IS OLD.min_quantity
        AND NEW.max_quantity IS OLD.max_quantity
        AND NEW.min_notional IS OLD.min_notional
        AND NEW.percent_price_multiplier_up IS OLD.percent_price_multiplier_up
        AND NEW.percent_price_multiplier_down IS OLD.percent_price_multiplier_down
        AND NEW.percent_price_avg_price_mins IS OLD.percent_price_avg_price_mins
        AND NEW.created_at IS OLD.created_at
    """
    op.execute(f"""
        CREATE TRIGGER trg_paper_trading_rules_immutable_update
        BEFORE UPDATE ON paper_trading_rules
        WHEN NOT (
            (
                OLD.status = 'DRAFT' AND NEW.status = 'DRAFT'
                AND OLD.validation_status = 'PENDING' AND NEW.validation_status = 'VALIDATED'
                AND NEW.approved_at IS OLD.approved_at
                AND NEW.approved_by IS OLD.approved_by
                AND NEW.approval_reason IS OLD.approval_reason
                AND {same}
            )
            OR
            (
                OLD.status = 'DRAFT' AND NEW.status = 'APPROVED'
                AND NEW.validation_status IS OLD.validation_status
                AND NEW.approved_at IS NOT NULL
                AND NEW.approved_by IS NOT NULL AND length(trim(NEW.approved_by)) > 0
                AND NEW.approval_reason IS NOT NULL AND length(trim(NEW.approval_reason)) > 0
                AND {same}
            )
            OR
            (
                OLD.status = 'APPROVED' AND NEW.status = 'RETIRED'
                AND NEW.validation_status IS OLD.validation_status
                AND NEW.approved_at IS OLD.approved_at
                AND NEW.approved_by IS OLD.approved_by
                AND NEW.approval_reason IS OLD.approval_reason
                AND {same}
            )
        )
        BEGIN SELECT RAISE(ABORT, 'paper trading rules are immutable outside approved transitions'); END;
    """)


def _create_postgresql_guards() -> None:
    op.execute("""
        CREATE FUNCTION validate_percent_price_validation_evidence()
        RETURNS trigger AS $fn$
        DECLARE rule_row paper_trading_rules%ROWTYPE;
        BEGIN
            SELECT * INTO rule_row FROM paper_trading_rules
            WHERE id = NEW.rule_id FOR SHARE;
            IF NOT FOUND OR rule_row.version <> NEW.rule_version
               OR rule_row.symbol <> NEW.symbol
               OR rule_row.status <> 'DRAFT'
               OR rule_row.validation_status <> 'PENDING'
               OR rule_row.percent_price_multiplier_up IS NULL
               OR NOT (
                    (NEW.source = 'BINANCE_REFERENCE_PRICE' AND NEW.interval_minutes IS NULL)
                    OR (NEW.source IN ('BINANCE_AVERAGE_PRICE', 'BINANCE_AGG_TRADES_VWAP')
                        AND rule_row.percent_price_avg_price_mins > 0
                        AND NEW.interval_minutes = rule_row.percent_price_avg_price_mins)
                    OR (NEW.source = 'BINANCE_LAST_TRADE'
                        AND rule_row.percent_price_avg_price_mins = 0
                        AND NEW.interval_minutes = 0)
               )
            THEN
                RAISE EXCEPTION 'PERCENT_PRICE validation evidence does not match pending rule';
            END IF;
            RETURN NEW;
        END;
        $fn$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_percent_price_validation_evidence_insert
        BEFORE INSERT ON percent_price_rule_validations
        FOR EACH ROW EXECUTE FUNCTION validate_percent_price_validation_evidence();
    """)
    op.execute("""
        CREATE FUNCTION prevent_percent_price_validation_evidence_mutation()
        RETURNS trigger AS $fn$
        BEGIN
            RAISE EXCEPTION 'PERCENT_PRICE validation evidence is immutable';
        END;
        $fn$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_percent_price_validation_evidence_immutable
        BEFORE UPDATE OR DELETE ON percent_price_rule_validations
        FOR EACH ROW EXECUTE FUNCTION prevent_percent_price_validation_evidence_mutation();
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION prevent_paper_trading_rule_validation_mutation()
        RETURNS trigger AS $fn$
        BEGIN
            IF OLD.validation_status = 'PENDING'
               AND NEW.validation_status = 'VALIDATED'
               AND OLD.status = 'DRAFT' AND NEW.status = 'DRAFT'
               AND NEW.percent_price_multiplier_up IS NOT NULL
               AND EXISTS (
                    SELECT 1 FROM percent_price_rule_validations v
                    WHERE v.rule_id = NEW.id
                      AND v.rule_version = NEW.version
                      AND v.symbol = NEW.symbol
               )
            THEN RETURN NEW; END IF;
            IF NEW.validation_status IS NOT DISTINCT FROM OLD.validation_status
            THEN RETURN NEW; END IF;
            RAISE EXCEPTION 'paper trading rule validation requires matching evidence';
        END;
        $fn$ LANGUAGE plpgsql;
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION prevent_paper_trading_rule_mutation()
        RETURNS trigger AS $fn$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'paper trading rules cannot be deleted';
            END IF;

            IF OLD.status = 'DRAFT' AND NEW.status = 'DRAFT'
               AND OLD.validation_status = 'PENDING' AND NEW.validation_status = 'VALIDATED'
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
               AND NEW.percent_price_multiplier_up IS NOT DISTINCT FROM OLD.percent_price_multiplier_up
               AND NEW.percent_price_multiplier_down IS NOT DISTINCT FROM OLD.percent_price_multiplier_down
               AND NEW.percent_price_avg_price_mins IS NOT DISTINCT FROM OLD.percent_price_avg_price_mins
               AND NEW.created_at IS NOT DISTINCT FROM OLD.created_at
               AND NEW.approved_at IS NOT DISTINCT FROM OLD.approved_at
               AND NEW.approved_by IS NOT DISTINCT FROM OLD.approved_by
               AND NEW.approval_reason IS NOT DISTINCT FROM OLD.approval_reason
            THEN RETURN NEW; END IF;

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
               AND NEW.percent_price_multiplier_up IS NOT DISTINCT FROM OLD.percent_price_multiplier_up
               AND NEW.percent_price_multiplier_down IS NOT DISTINCT FROM OLD.percent_price_multiplier_down
               AND NEW.percent_price_avg_price_mins IS NOT DISTINCT FROM OLD.percent_price_avg_price_mins
               AND NEW.validation_status IS NOT DISTINCT FROM OLD.validation_status
               AND NEW.created_at IS NOT DISTINCT FROM OLD.created_at
               AND NEW.approved_at IS NOT NULL
               AND NEW.approved_by IS NOT NULL AND length(trim(NEW.approved_by)) > 0
               AND NEW.approval_reason IS NOT NULL AND length(trim(NEW.approval_reason)) > 0
            THEN RETURN NEW; END IF;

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
               AND NEW.percent_price_multiplier_up IS NOT DISTINCT FROM OLD.percent_price_multiplier_up
               AND NEW.percent_price_multiplier_down IS NOT DISTINCT FROM OLD.percent_price_multiplier_down
               AND NEW.percent_price_avg_price_mins IS NOT DISTINCT FROM OLD.percent_price_avg_price_mins
               AND NEW.validation_status IS NOT DISTINCT FROM OLD.validation_status
               AND NEW.created_at IS NOT DISTINCT FROM OLD.created_at
               AND NEW.approved_at IS NOT DISTINCT FROM OLD.approved_at
               AND NEW.approved_by IS NOT DISTINCT FROM OLD.approved_by
               AND NEW.approval_reason IS NOT DISTINCT FROM OLD.approval_reason
            THEN RETURN NEW; END IF;

            RAISE EXCEPTION 'paper trading rules are immutable outside approved transitions';
        END;
        $fn$ LANGUAGE plpgsql;
    """)


def upgrade() -> None:
    op.create_table(
        "percent_price_rule_validations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("rule_id", sa.String(length=36), sa.ForeignKey("paper_trading_rules.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("rule_version", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("interval_minutes", sa.Integer(), nullable=True),
        sa.Column("reference_price", sa.Numeric(24, 12), nullable=False),
        sa.Column("source_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metadata_snapshot", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("rule_id", "rule_version", name="uq_percent_price_rule_validations_rule_version"),
        sa.CheckConstraint(
            "source IN ('BINANCE_REFERENCE_PRICE', 'BINANCE_AVERAGE_PRICE', 'BINANCE_AGG_TRADES_VWAP', 'BINANCE_LAST_TRADE')",
            name="ck_percent_price_rule_validations_source",
        ),
        sa.CheckConstraint("reference_price > 0", name="ck_percent_price_validation_price_positive"),
        sa.CheckConstraint("interval_minutes IS NULL OR interval_minutes >= 0", name="ck_percent_price_validation_interval"),
    )

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        _create_sqlite_guards()
    elif bind.dialect.name == "postgresql":
        _create_postgresql_guards()


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        for trigger in (
            "trg_percent_price_validation_evidence_insert",
            "trg_percent_price_validation_evidence_immutable_update",
            "trg_percent_price_validation_evidence_immutable_delete",
            "trg_paper_trading_rules_validation_immutable",
            "trg_paper_trading_rules_immutable_update",
        ):
            op.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        # Restore the fail-closed validation immutability from revision 0014.
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_validation_immutable
            BEFORE UPDATE ON paper_trading_rules
            WHEN NEW.validation_status != OLD.validation_status
            BEGIN SELECT RAISE(ABORT, 'paper trading rule validation state is immutable'); END;
        """)
    elif bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_percent_price_validation_evidence_insert ON percent_price_rule_validations")
        op.execute("DROP TRIGGER IF EXISTS trg_percent_price_validation_evidence_immutable ON percent_price_rule_validations")
        op.execute("DROP FUNCTION IF EXISTS validate_percent_price_validation_evidence()")
        op.execute("DROP FUNCTION IF EXISTS prevent_percent_price_validation_evidence_mutation()")
        # A downgrade must not leave the relaxed validation transition in place.
        op.execute("""
            CREATE OR REPLACE FUNCTION prevent_paper_trading_rule_validation_mutation()
            RETURNS trigger AS $fn$
            BEGIN
                IF NEW.validation_status IS DISTINCT FROM OLD.validation_status THEN
                    RAISE EXCEPTION 'paper trading rule validation state is immutable';
                END IF;
                RETURN NEW;
            END;
            $fn$ LANGUAGE plpgsql;
        """)
    if bind.dialect.name == "sqlite":
        same = """
            NEW.id IS OLD.id AND NEW.symbol IS OLD.symbol
            AND NEW.quote_currency IS OLD.quote_currency AND NEW.version IS OLD.version
            AND NEW.provider IS OLD.provider AND NEW.source_reference IS OLD.source_reference
            AND NEW.captured_at IS OLD.captured_at AND NEW.tick_size IS OLD.tick_size
            AND NEW.step_size IS OLD.step_size AND NEW.min_quantity IS OLD.min_quantity
            AND NEW.max_quantity IS OLD.max_quantity AND NEW.min_notional IS OLD.min_notional
            AND NEW.percent_price_multiplier_up IS OLD.percent_price_multiplier_up
            AND NEW.percent_price_multiplier_down IS OLD.percent_price_multiplier_down
            AND NEW.percent_price_avg_price_mins IS OLD.percent_price_avg_price_mins
            AND NEW.validation_status IS OLD.validation_status
            AND NEW.created_at IS OLD.created_at
        """
        op.execute(f"""
            CREATE TRIGGER trg_paper_trading_rules_immutable_update
            BEFORE UPDATE ON paper_trading_rules
            WHEN NOT (
                (OLD.status = 'DRAFT' AND NEW.status = 'APPROVED'
                 AND NEW.approved_at IS NOT NULL AND NEW.approved_by IS NOT NULL
                 AND length(trim(NEW.approved_by)) > 0
                 AND NEW.approval_reason IS NOT NULL
                 AND length(trim(NEW.approval_reason)) > 0
                 AND {same})
                OR
                (OLD.status = 'APPROVED' AND NEW.status = 'RETIRED'
                 AND NEW.approved_at IS OLD.approved_at
                 AND NEW.approved_by IS OLD.approved_by
                 AND NEW.approval_reason IS OLD.approval_reason
                 AND {same})
            )
            BEGIN SELECT RAISE(ABORT, 'paper trading rules are immutable outside approval transitions'); END;
        """)
    op.drop_table("percent_price_rule_validations")
