"""Persist and guard immutable PERCENT_PRICE reservation evidence.

Revision ID: 0017_pct_price_reservation_evidence
Revises: 0016_pct_price_validation
"""
from alembic import op
import sqlalchemy as sa


revision = "0017_pct_price_reservation_evidence"
down_revision = "0016_pct_price_validation"
branch_labels = None
depends_on = None


def _sqlite_guards() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_paper_cash_reservations_immutable_update")
    op.execute("DROP TRIGGER IF EXISTS trg_paper_cash_reservations_market_rule_insert")
    op.execute("""
        CREATE TRIGGER trg_paper_cash_reservations_immutable_update
        BEFORE UPDATE ON paper_cash_reservations
        WHEN NOT (
            OLD.status = 'ACTIVE' AND NEW.status IN ('RELEASED', 'CONSUMED')
            AND NEW.resolved_at IS NOT NULL
            AND NEW.id = OLD.id AND NEW.portfolio_id = OLD.portfolio_id
            AND NEW.order_id = OLD.order_id
            AND NEW.cost_policy_id IS OLD.cost_policy_id
            AND NEW.cost_policy_version IS OLD.cost_policy_version
            AND NEW.notional IS OLD.notional
            AND NEW.fee_allowance IS OLD.fee_allowance
            AND NEW.slippage_allowance IS OLD.slippage_allowance
            AND NEW.trading_rule_id IS OLD.trading_rule_id
            AND NEW.trading_rule_version IS OLD.trading_rule_version
            AND NEW.tick_size IS OLD.tick_size AND NEW.step_size IS OLD.step_size
            AND NEW.min_quantity IS OLD.min_quantity AND NEW.max_quantity IS OLD.max_quantity
            AND NEW.min_notional IS OLD.min_notional
            AND NEW.percent_price_evidence IS OLD.percent_price_evidence
            AND NEW.amount = OLD.amount AND NEW.currency = OLD.currency
            AND NEW.idempotency_key = OLD.idempotency_key AND NEW.created_at = OLD.created_at
        )
        BEGIN SELECT RAISE(ABORT, 'paper cash reservation snapshots are immutable'); END;
    """)
    op.execute("""
        CREATE TRIGGER trg_paper_cash_reservations_market_rule_insert
        BEFORE INSERT ON paper_cash_reservations
        WHEN (
            (NEW.trading_rule_id IS NULL AND NEW.percent_price_evidence IS NOT NULL)
            OR
            (NEW.trading_rule_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM paper_trading_rules r
                WHERE r.id = NEW.trading_rule_id
                  AND r.version = NEW.trading_rule_version
                  AND r.symbol = (SELECT o.symbol FROM paper_orders o WHERE o.id = NEW.order_id)
                  AND r.quote_currency = NEW.currency
                  AND r.status = 'APPROVED'
                  AND r.tick_size = NEW.tick_size
                  AND r.step_size = NEW.step_size
                  AND r.min_quantity = NEW.min_quantity
                  AND r.max_quantity = NEW.max_quantity
                  AND r.min_notional = NEW.min_notional
                  AND (
                    (r.percent_price_multiplier_up IS NULL AND NEW.percent_price_evidence IS NULL)
                    OR
                    (r.percent_price_multiplier_up IS NOT NULL
                     AND json_extract(NEW.percent_price_evidence, '$.accepted') = 1
                     AND json_extract(NEW.percent_price_evidence, '$.rule_id') = r.id
                     AND CAST(json_extract(NEW.percent_price_evidence, '$.rule_version') AS INTEGER) = r.version
                     AND json_extract(NEW.percent_price_evidence, '$.symbol') = r.symbol)
                  )
            ))
        )
        BEGIN
            SELECT RAISE(ABORT, 'paper reservation market rule or PERCENT_PRICE evidence mismatch');
        END;
    """)


def _postgresql_guards() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION prevent_paper_cash_reservation_mutation()
        RETURNS trigger AS $fn$
        BEGIN
            IF OLD.status = 'ACTIVE' AND NEW.status IN ('RELEASED', 'CONSUMED')
               AND NEW.resolved_at IS NOT NULL
               AND NEW.id IS NOT DISTINCT FROM OLD.id
               AND NEW.portfolio_id IS NOT DISTINCT FROM OLD.portfolio_id
               AND NEW.order_id IS NOT DISTINCT FROM OLD.order_id
               AND NEW.cost_policy_id IS NOT DISTINCT FROM OLD.cost_policy_id
               AND NEW.cost_policy_version IS NOT DISTINCT FROM OLD.cost_policy_version
               AND NEW.notional IS NOT DISTINCT FROM OLD.notional
               AND NEW.fee_allowance IS NOT DISTINCT FROM OLD.fee_allowance
               AND NEW.slippage_allowance IS NOT DISTINCT FROM OLD.slippage_allowance
               AND NEW.trading_rule_id IS NOT DISTINCT FROM OLD.trading_rule_id
               AND NEW.trading_rule_version IS NOT DISTINCT FROM OLD.trading_rule_version
               AND NEW.tick_size IS NOT DISTINCT FROM OLD.tick_size
               AND NEW.step_size IS NOT DISTINCT FROM OLD.step_size
               AND NEW.min_quantity IS NOT DISTINCT FROM OLD.min_quantity
               AND NEW.max_quantity IS NOT DISTINCT FROM OLD.max_quantity
               AND NEW.min_notional IS NOT DISTINCT FROM OLD.min_notional
               AND NEW.percent_price_evidence IS NOT DISTINCT FROM OLD.percent_price_evidence
               AND NEW.amount IS NOT DISTINCT FROM OLD.amount
               AND NEW.currency IS NOT DISTINCT FROM OLD.currency
               AND NEW.idempotency_key IS NOT DISTINCT FROM OLD.idempotency_key
               AND NEW.created_at IS NOT DISTINCT FROM OLD.created_at
            THEN RETURN NEW; END IF;
            RAISE EXCEPTION 'paper cash reservation snapshots are immutable';
        END;
        $fn$ LANGUAGE plpgsql;
    """)
    op.execute("DROP TRIGGER IF EXISTS trg_paper_cash_reservations_market_rule_insert ON paper_cash_reservations")
    op.execute("DROP FUNCTION IF EXISTS validate_paper_cash_reservation_market_rule()")
    op.execute("""
        CREATE FUNCTION validate_paper_cash_reservation_market_rule()
        RETURNS trigger AS $fn$
        DECLARE rule_row paper_trading_rules%ROWTYPE;
        order_symbol varchar(32);
        evidence_ok boolean;
        BEGIN
            IF NEW.trading_rule_id IS NULL THEN
                IF NEW.percent_price_evidence IS NOT NULL THEN
                    RAISE EXCEPTION 'PERCENT_PRICE evidence requires an approved market rule';
                END IF;
                RETURN NEW;
            END IF;
            SELECT symbol INTO order_symbol FROM paper_orders WHERE id = NEW.order_id;
            SELECT * INTO rule_row FROM paper_trading_rules
            WHERE id = NEW.trading_rule_id FOR SHARE;
            IF NOT FOUND OR rule_row.status <> 'APPROVED'
               OR rule_row.version <> NEW.trading_rule_version
               OR rule_row.symbol <> order_symbol
               OR rule_row.quote_currency <> NEW.currency
               OR rule_row.tick_size <> NEW.tick_size
               OR rule_row.step_size <> NEW.step_size
               OR rule_row.min_quantity <> NEW.min_quantity
               OR rule_row.max_quantity <> NEW.max_quantity
               OR rule_row.min_notional <> NEW.min_notional
            THEN
                RAISE EXCEPTION 'paper reservation market rule snapshot does not match an approved rule';
            END IF;
            IF rule_row.percent_price_multiplier_up IS NULL THEN
                IF NEW.percent_price_evidence IS NOT NULL THEN
                    RAISE EXCEPTION 'unexpected PERCENT_PRICE evidence for rule without filter';
                END IF;
            ELSE
                evidence_ok := NEW.percent_price_evidence IS NOT NULL
                    AND NEW.percent_price_evidence->>'accepted' = 'true'
                    AND NEW.percent_price_evidence->>'rule_id' = rule_row.id
                    AND NEW.percent_price_evidence->>'rule_version' = rule_row.version::text
                    AND NEW.percent_price_evidence->>'symbol' = rule_row.symbol;
                IF NOT evidence_ok THEN
                    RAISE EXCEPTION 'approved PERCENT_PRICE rule requires matching accepted evidence';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $fn$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_paper_cash_reservations_market_rule_insert
        BEFORE INSERT ON paper_cash_reservations
        FOR EACH ROW EXECUTE FUNCTION validate_paper_cash_reservation_market_rule();
    """)


def upgrade() -> None:
    op.add_column(
        "paper_cash_reservations",
        sa.Column("percent_price_evidence", sa.JSON(), nullable=True),
    )
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        _sqlite_guards()
    elif bind.dialect.name == "postgresql":
        _postgresql_guards()


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_cash_reservations_market_rule_insert")
        op.execute("DROP TRIGGER IF EXISTS trg_paper_cash_reservations_immutable_update")
        op.execute("""
            CREATE TRIGGER trg_paper_cash_reservations_immutable_update
            BEFORE UPDATE ON paper_cash_reservations
            WHEN NOT (
                OLD.status = 'ACTIVE' AND NEW.status IN ('RELEASED', 'CONSUMED')
                AND NEW.resolved_at IS NOT NULL
                AND NEW.id = OLD.id AND NEW.portfolio_id = OLD.portfolio_id
                AND NEW.order_id = OLD.order_id
                AND NEW.cost_policy_id IS OLD.cost_policy_id
                AND NEW.cost_policy_version IS OLD.cost_policy_version
                AND NEW.notional IS OLD.notional
                AND NEW.fee_allowance IS OLD.fee_allowance
                AND NEW.slippage_allowance IS OLD.slippage_allowance
                AND NEW.trading_rule_id IS OLD.trading_rule_id
                AND NEW.trading_rule_version IS OLD.trading_rule_version
                AND NEW.tick_size IS OLD.tick_size AND NEW.step_size IS OLD.step_size
                AND NEW.min_quantity IS OLD.min_quantity AND NEW.max_quantity IS OLD.max_quantity
                AND NEW.min_notional IS OLD.min_notional
                AND NEW.amount = OLD.amount AND NEW.currency = OLD.currency
                AND NEW.idempotency_key = OLD.idempotency_key AND NEW.created_at = OLD.created_at
            )
            BEGIN SELECT RAISE(ABORT, 'paper cash reservation snapshots are immutable'); END;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_cash_reservations_market_rule_insert
            BEFORE INSERT ON paper_cash_reservations
            WHEN NEW.trading_rule_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM paper_trading_rules r
                WHERE r.id = NEW.trading_rule_id
                  AND r.version = NEW.trading_rule_version
                  AND r.symbol = (SELECT o.symbol FROM paper_orders o WHERE o.id = NEW.order_id)
                  AND r.quote_currency = NEW.currency
                  AND r.status = 'APPROVED'
                  AND r.tick_size = NEW.tick_size AND r.step_size = NEW.step_size
                  AND r.min_quantity = NEW.min_quantity AND r.max_quantity = NEW.max_quantity
                  AND r.min_notional = NEW.min_notional
            )
            BEGIN SELECT RAISE(ABORT, 'paper reservation market rule snapshot does not match an approved rule'); END;
        """)
    elif bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_cash_reservations_market_rule_insert ON paper_cash_reservations")
        op.execute("DROP FUNCTION IF EXISTS validate_paper_cash_reservation_market_rule()")
        op.execute("""
            CREATE OR REPLACE FUNCTION prevent_paper_cash_reservation_mutation()
            RETURNS trigger AS $fn$
            BEGIN
                IF OLD.status = 'ACTIVE' AND NEW.status IN ('RELEASED', 'CONSUMED')
                   AND NEW.resolved_at IS NOT NULL
                   AND NEW.id IS NOT DISTINCT FROM OLD.id
                   AND NEW.portfolio_id IS NOT DISTINCT FROM OLD.portfolio_id
                   AND NEW.order_id IS NOT DISTINCT FROM OLD.order_id
                   AND NEW.cost_policy_id IS NOT DISTINCT FROM OLD.cost_policy_id
                   AND NEW.cost_policy_version IS NOT DISTINCT FROM OLD.cost_policy_version
                   AND NEW.notional IS NOT DISTINCT FROM OLD.notional
                   AND NEW.fee_allowance IS NOT DISTINCT FROM OLD.fee_allowance
                   AND NEW.slippage_allowance IS NOT DISTINCT FROM OLD.slippage_allowance
                   AND NEW.trading_rule_id IS NOT DISTINCT FROM OLD.trading_rule_id
                   AND NEW.trading_rule_version IS NOT DISTINCT FROM OLD.trading_rule_version
                   AND NEW.tick_size IS NOT DISTINCT FROM OLD.tick_size
                   AND NEW.step_size IS NOT DISTINCT FROM OLD.step_size
                   AND NEW.min_quantity IS NOT DISTINCT FROM OLD.min_quantity
                   AND NEW.max_quantity IS NOT DISTINCT FROM OLD.max_quantity
                   AND NEW.min_notional IS NOT DISTINCT FROM OLD.min_notional
                   AND NEW.amount IS NOT DISTINCT FROM OLD.amount
                   AND NEW.currency IS NOT DISTINCT FROM OLD.currency
                   AND NEW.idempotency_key IS NOT DISTINCT FROM OLD.idempotency_key
                   AND NEW.created_at IS NOT DISTINCT FROM OLD.created_at
                THEN RETURN NEW; END IF;
                RAISE EXCEPTION 'paper cash reservation snapshots are immutable';
            END;
            $fn$ LANGUAGE plpgsql;
        """)
        op.execute("""
            CREATE FUNCTION validate_paper_cash_reservation_market_rule()
            RETURNS trigger AS $fn$
            DECLARE rule_row paper_trading_rules%ROWTYPE;
            order_symbol varchar(32);
            BEGIN
                IF NEW.trading_rule_id IS NULL THEN RETURN NEW; END IF;
                SELECT symbol INTO order_symbol FROM paper_orders WHERE id = NEW.order_id;
                SELECT * INTO rule_row FROM paper_trading_rules
                WHERE id = NEW.trading_rule_id FOR SHARE;
                IF NOT FOUND OR rule_row.status <> 'APPROVED'
                   OR rule_row.version <> NEW.trading_rule_version
                   OR rule_row.symbol <> order_symbol
                   OR rule_row.quote_currency <> NEW.currency
                   OR rule_row.tick_size <> NEW.tick_size
                   OR rule_row.step_size <> NEW.step_size
                   OR rule_row.min_quantity <> NEW.min_quantity
                   OR rule_row.max_quantity <> NEW.max_quantity
                   OR rule_row.min_notional <> NEW.min_notional
                THEN RAISE EXCEPTION 'paper reservation market rule snapshot does not match an approved rule'; END IF;
                RETURN NEW;
            END;
            $fn$ LANGUAGE plpgsql;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_cash_reservations_market_rule_insert
            BEFORE INSERT ON paper_cash_reservations
            FOR EACH ROW EXECUTE FUNCTION validate_paper_cash_reservation_market_rule();
        """)
    op.drop_column("paper_cash_reservations", "percent_price_evidence")
