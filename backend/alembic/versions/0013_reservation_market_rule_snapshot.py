"""Attach immutable approved market-rule snapshots to paper reservations.

Revision ID: 0013_reservation_market_rule_snapshot
Revises: 0012_paper_trading_rules
"""
from alembic import op
import sqlalchemy as sa


revision = "0013_resv_market_rules"
down_revision = "0012_paper_trading_rules"
branch_labels = None
depends_on = None


def _create_sqlite_trigger() -> None:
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


def _create_sqlite_insert_guard() -> None:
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
              AND r.tick_size = NEW.tick_size
              AND r.step_size = NEW.step_size
              AND r.min_quantity = NEW.min_quantity
              AND r.max_quantity = NEW.max_quantity
              AND r.min_notional = NEW.min_notional
        )
        BEGIN
            SELECT RAISE(ABORT, 'paper reservation market rule snapshot does not match an approved rule');
        END;
    """)


def _create_postgresql_insert_guard() -> None:
    op.execute("""
        CREATE FUNCTION validate_paper_cash_reservation_market_rule()
        RETURNS trigger AS $fn$
        DECLARE rule_row paper_trading_rules%ROWTYPE;
        order_symbol varchar(32);
        BEGIN
            IF NEW.trading_rule_id IS NULL THEN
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
            RETURN NEW;
        END;
        $fn$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_paper_cash_reservations_market_rule_insert
        BEFORE INSERT ON paper_cash_reservations
        FOR EACH ROW EXECUTE FUNCTION validate_paper_cash_reservation_market_rule();
    """)


def _create_postgresql_trigger() -> None:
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


def upgrade() -> None:
    bind = op.get_bind()
    legacy_active = bind.execute(
        sa.text(
            "SELECT count(*) FROM paper_cash_reservations "
            "WHERE status = 'ACTIVE'"
        )
    ).scalar_one()
    if legacy_active:
        raise RuntimeError(
            "La migración 0013 requiere resolver/cancelar las reservas ACTIVE existentes "
            "antes de añadir snapshots de reglas de mercado; no se inventarán filtros históricos."
        )

    with op.batch_alter_table("paper_cash_reservations") as batch_op:
        batch_op.add_column(sa.Column("trading_rule_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("trading_rule_version", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("tick_size", sa.Numeric(24, 8), nullable=True))
        batch_op.add_column(sa.Column("step_size", sa.Numeric(24, 8), nullable=True))
        batch_op.add_column(sa.Column("min_quantity", sa.Numeric(24, 8), nullable=True))
        batch_op.add_column(sa.Column("max_quantity", sa.Numeric(24, 8), nullable=True))
        batch_op.add_column(sa.Column("min_notional", sa.Numeric(24, 8), nullable=True))
        batch_op.create_foreign_key(
            "fk_paper_cash_reservations_trading_rule", "paper_trading_rules",
            ["trading_rule_id"], ["id"], ondelete="RESTRICT",
        )
        batch_op.create_check_constraint(
            "ck_paper_cash_reservations_trading_rule_snapshot",
            "(trading_rule_id IS NULL AND trading_rule_version IS NULL AND tick_size IS NULL "
            "AND step_size IS NULL AND min_quantity IS NULL AND max_quantity IS NULL AND min_notional IS NULL) OR "
            "(trading_rule_id IS NOT NULL AND trading_rule_version IS NOT NULL AND trading_rule_version > 0 "
            "AND tick_size IS NOT NULL AND tick_size > 0 AND step_size IS NOT NULL AND step_size > 0 "
            "AND min_quantity IS NOT NULL AND min_quantity > 0 AND max_quantity IS NOT NULL "
            "AND max_quantity >= min_quantity AND min_notional IS NOT NULL AND min_notional > 0)",
        )

    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_cash_reservations_immutable_update")
        _create_sqlite_trigger()
        _create_sqlite_insert_guard()
    elif bind.dialect.name == "postgresql":
        _create_postgresql_trigger()
        _create_postgresql_insert_guard()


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
                AND NEW.amount = OLD.amount AND NEW.currency = OLD.currency
                AND NEW.idempotency_key = OLD.idempotency_key AND NEW.created_at = OLD.created_at
            )
            BEGIN SELECT RAISE(ABORT, 'paper cash reservation snapshot is immutable'); END;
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
                   AND NEW.amount IS NOT DISTINCT FROM OLD.amount
                   AND NEW.currency IS NOT DISTINCT FROM OLD.currency
                   AND NEW.idempotency_key IS NOT DISTINCT FROM OLD.idempotency_key
                   AND NEW.created_at IS NOT DISTINCT FROM OLD.created_at
                THEN RETURN NEW; END IF;
                RAISE EXCEPTION 'paper cash reservation snapshot is immutable';
            END;
            $fn$ LANGUAGE plpgsql;
        """)
    with op.batch_alter_table("paper_cash_reservations") as batch_op:
        batch_op.drop_constraint("ck_paper_cash_reservations_trading_rule_snapshot", type_="check")
        batch_op.drop_constraint("fk_paper_cash_reservations_trading_rule", type_="foreignkey")
        for column in (
            "min_notional", "max_quantity", "min_quantity", "step_size",
            "tick_size", "trading_rule_version", "trading_rule_id",
        ):
            batch_op.drop_column(column)
