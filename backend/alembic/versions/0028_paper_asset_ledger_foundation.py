"""Create passive PAPER cash and base-asset ledger foundations.

Revision ID: 0028_asset_ledger_foundation
Revises: 0027_eval_append_only
"""
from alembic import op
import sqlalchemy as sa


revision = "0028_asset_ledger_foundation"
down_revision = "0027_eval_append_only"
branch_labels = None
depends_on = None


def _sqlite_triggers() -> None:
    op.execute("""
        CREATE TRIGGER trg_paper_fills_identity_insert
        BEFORE INSERT ON paper_fills
        WHEN NEW.symbol IS NULL OR NEW.side IS NULL OR NEW.trade_action IS NULL
          OR NEW.base_asset IS NULL OR NEW.quote_asset IS NULL
          OR NEW.trading_rule_id IS NULL OR NEW.trading_rule_version IS NULL
          OR NEW.side <> 'LONG' OR NEW.trade_action <> 'BUY'
          OR NEW.quote_asset <> 'USDT' OR NEW.fee_currency <> 'USDT'
          OR NOT EXISTS (
            SELECT 1 FROM paper_orders o
            WHERE o.id = NEW.order_id AND o.symbol = NEW.symbol
              AND o.side = NEW.side AND o.trade_action = NEW.trade_action
              AND o.order_type = 'LIMIT'
          )
          OR NOT EXISTS (
            SELECT 1 FROM paper_trading_rules r
            WHERE r.id = NEW.trading_rule_id
              AND r.version = NEW.trading_rule_version
              AND r.symbol = NEW.symbol
              AND r.quote_currency = NEW.quote_asset
              AND r.base_asset = NEW.base_asset
              AND r.status = 'APPROVED'
              AND r.validation_status = 'VALIDATED'
              AND r.min_price IS NOT NULL AND r.max_price IS NOT NULL
          )
          OR NOT EXISTS (
            SELECT 1 FROM paper_execution_events e
            WHERE e.id = NEW.execution_event_id
              AND e.order_id = NEW.order_id
              AND e.event_type IN ('PARTIALLY_FILLED', 'FILLED')
          )
          OR (NEW.source_quote_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM market_quotes q
            WHERE q.id = NEW.source_quote_id AND q.symbol = NEW.symbol
          ))
        BEGIN
            SELECT RAISE(ABORT, 'new PAPER fill requires verified immutable BUY Spot identity');
        END;
    """)
    op.execute("""
        CREATE TRIGGER trg_ledger_entries_paper_settlement_insert
        BEFORE INSERT ON ledger_entries
        WHEN
          ((NEW.fill_id IS NULL) <> (NEW.order_id IS NULL))
          OR (NEW.fill_id IS NULL AND NEW.entry_type NOT IN ('INITIAL_DEPOSIT', 'DEPOSIT', 'WITHDRAWAL'))
          OR (NEW.fill_id IS NOT NULL AND (
            NEW.entry_type <> 'PAPER_BUY_SETTLEMENT'
            OR NEW.amount >= 0 OR NEW.currency <> 'USDT'
            OR NOT EXISTS (
              SELECT 1 FROM paper_fills f
              JOIN paper_orders o ON o.id = f.order_id
              WHERE f.id = NEW.fill_id AND f.order_id = NEW.order_id
                AND o.portfolio_id = NEW.portfolio_id
                AND f.quote_asset = NEW.currency
                AND f.trade_action = 'BUY' AND f.side = 'LONG'
                AND f.fee_currency = 'USDT'
            )
          ))
        BEGIN
            SELECT RAISE(ABORT, 'invalid PAPER cash settlement linkage, sign or currency');
        END;
    """)
    op.execute("""
        CREATE TRIGGER trg_ledger_entries_paper_settlement_update
        BEFORE UPDATE ON ledger_entries
        WHEN OLD.fill_id IS NOT NULL OR OLD.entry_type = 'PAPER_BUY_SETTLEMENT'
          OR NEW.fill_id IS NOT NULL OR NEW.entry_type = 'PAPER_BUY_SETTLEMENT'
        BEGIN
            SELECT RAISE(ABORT, 'PAPER cash settlements are immutable');
        END;
    """)
    op.execute("""
        CREATE TRIGGER trg_ledger_entries_paper_settlement_delete
        BEFORE DELETE ON ledger_entries
        WHEN OLD.fill_id IS NOT NULL OR OLD.entry_type = 'PAPER_BUY_SETTLEMENT'
        BEGIN
            SELECT RAISE(ABORT, 'PAPER cash settlements are immutable');
        END;
    """)
    op.execute("""
        CREATE TRIGGER trg_paper_asset_movements_validate_insert
        BEFORE INSERT ON paper_asset_movements
        WHEN NEW.movement_type <> 'FILL_BUY' OR NEW.amount <= 0
          OR NOT EXISTS (
            SELECT 1 FROM paper_fills f
            JOIN paper_orders o ON o.id = f.order_id
            WHERE f.id = NEW.fill_id AND f.order_id = NEW.order_id
              AND f.base_asset = NEW.asset AND f.quantity = NEW.amount
              AND f.trade_action = 'BUY' AND f.side = 'LONG'
              AND o.portfolio_id = NEW.portfolio_id
          )
        BEGIN
            SELECT RAISE(ABORT, 'invalid PAPER base-asset movement');
        END;
    """)
    op.execute("""
        CREATE TRIGGER trg_paper_asset_movements_immutable_update
        BEFORE UPDATE ON paper_asset_movements
        BEGIN
            SELECT RAISE(ABORT, 'PAPER asset movements are immutable');
        END;
    """)
    op.execute("""
        CREATE TRIGGER trg_paper_asset_movements_immutable_delete
        BEFORE DELETE ON paper_asset_movements
        BEGIN
            SELECT RAISE(ABORT, 'PAPER asset movements are immutable');
        END;
    """)


def _postgres_triggers() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_paper_fill_identity()
        RETURNS trigger AS $fn$
        BEGIN
            IF NEW.symbol IS NULL OR NEW.side IS NULL OR NEW.trade_action IS NULL
               OR NEW.base_asset IS NULL OR NEW.quote_asset IS NULL
               OR NEW.trading_rule_id IS NULL OR NEW.trading_rule_version IS NULL
               OR NEW.side <> 'LONG' OR NEW.trade_action <> 'BUY'
               OR NEW.quote_asset <> 'USDT' OR NEW.fee_currency <> 'USDT'
               OR NOT EXISTS (
                 SELECT 1 FROM paper_orders o
                 WHERE o.id = NEW.order_id AND o.symbol = NEW.symbol
                   AND o.side = NEW.side AND o.trade_action = NEW.trade_action
                   AND o.order_type = 'LIMIT'
               )
               OR NOT EXISTS (
                 SELECT 1 FROM paper_trading_rules r
                 WHERE r.id = NEW.trading_rule_id
                   AND r.version = NEW.trading_rule_version
                   AND r.symbol = NEW.symbol
                   AND r.quote_currency = NEW.quote_asset
                   AND r.base_asset = NEW.base_asset
                   AND r.status = 'APPROVED'
                   AND r.validation_status = 'VALIDATED'
                   AND r.min_price IS NOT NULL AND r.max_price IS NOT NULL
               )
               OR NOT EXISTS (
                 SELECT 1 FROM paper_execution_events e
                 WHERE e.id = NEW.execution_event_id
                   AND e.order_id = NEW.order_id
                   AND e.event_type IN ('PARTIALLY_FILLED', 'FILLED')
               )
               OR (NEW.source_quote_id IS NOT NULL AND NOT EXISTS (
                 SELECT 1 FROM market_quotes q
                 WHERE q.id = NEW.source_quote_id AND q.symbol = NEW.symbol
               ))
            THEN
                RAISE EXCEPTION 'new PAPER fill requires verified immutable BUY Spot identity';
            END IF;
            RETURN NEW;
        END;
        $fn$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_paper_fills_identity_insert
        BEFORE INSERT ON paper_fills
        FOR EACH ROW EXECUTE FUNCTION guard_paper_fill_identity();
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_paper_cash_settlement()
        RETURNS trigger AS $fn$
        BEGIN
            IF TG_OP = 'INSERT' OR TG_OP = 'UPDATE' THEN
                IF (NEW.fill_id IS NULL) <> (NEW.order_id IS NULL)
                   OR (NEW.fill_id IS NULL AND NEW.entry_type NOT IN ('INITIAL_DEPOSIT', 'DEPOSIT', 'WITHDRAWAL'))
                   OR (NEW.fill_id IS NOT NULL AND (
                     NEW.entry_type <> 'PAPER_BUY_SETTLEMENT'
                     OR NEW.amount >= 0 OR NEW.currency <> 'USDT'
                     OR NOT EXISTS (
                       SELECT 1 FROM paper_fills f
                       JOIN paper_orders o ON o.id = f.order_id
                       WHERE f.id = NEW.fill_id AND f.order_id = NEW.order_id
                         AND o.portfolio_id = NEW.portfolio_id
                         AND f.quote_asset = NEW.currency
                         AND f.trade_action = 'BUY' AND f.side = 'LONG'
                         AND f.fee_currency = 'USDT'
                     )
                   ))
                THEN
                    RAISE EXCEPTION 'invalid PAPER cash settlement linkage, sign or currency';
                END IF;
                IF TG_OP = 'UPDATE' AND (
                    OLD.fill_id IS NOT NULL OR OLD.entry_type = 'PAPER_BUY_SETTLEMENT'
                    OR NEW.fill_id IS NOT NULL OR NEW.entry_type = 'PAPER_BUY_SETTLEMENT'
                ) THEN
                    RAISE EXCEPTION 'PAPER cash settlements are immutable';
                END IF;
                RETURN NEW;
            END IF;
            IF OLD.fill_id IS NOT NULL OR OLD.entry_type = 'PAPER_BUY_SETTLEMENT' THEN
                RAISE EXCEPTION 'PAPER cash settlements are immutable';
            END IF;
            RETURN OLD;
        END;
        $fn$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_ledger_entries_paper_settlement_guard
        BEFORE INSERT OR UPDATE OR DELETE ON ledger_entries
        FOR EACH ROW EXECUTE FUNCTION guard_paper_cash_settlement();
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_paper_asset_movement()
        RETURNS trigger AS $fn$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.movement_type <> 'FILL_BUY' OR NEW.amount <= 0
                   OR NOT EXISTS (
                     SELECT 1 FROM paper_fills f
                     JOIN paper_orders o ON o.id = f.order_id
                     WHERE f.id = NEW.fill_id AND f.order_id = NEW.order_id
                       AND f.base_asset = NEW.asset AND f.quantity = NEW.amount
                       AND f.trade_action = 'BUY' AND f.side = 'LONG'
                       AND o.portfolio_id = NEW.portfolio_id
                   )
                THEN
                    RAISE EXCEPTION 'invalid PAPER base-asset movement';
                END IF;
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'PAPER asset movements are immutable';
        END;
        $fn$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_paper_asset_movements_guard
        BEFORE INSERT OR UPDATE OR DELETE ON paper_asset_movements
        FOR EACH ROW EXECUTE FUNCTION guard_paper_asset_movement();
    """)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name not in {"sqlite", "postgresql"}:
        raise RuntimeError(f"Unsupported database dialect: {bind.dialect.name}")

    # Supporting unique keys make composite references prove the complete
    # order/rule/fill identity, not merely that an identifier exists.
    op.create_index("uq_paper_orders_id_portfolio", "paper_orders", ["id", "portfolio_id"], unique=True)
    op.create_index(
        "uq_paper_orders_id_symbol_side_action", "paper_orders",
        ["id", "symbol", "side", "trade_action"], unique=True,
    )
    op.create_index(
        "uq_paper_trading_rules_identity_snapshot", "paper_trading_rules",
        ["id", "version", "symbol", "quote_currency", "base_asset"], unique=True,
    )

    for name, column in (
        ("symbol", sa.String(32)),
        ("side", sa.String(8)),
        ("trade_action", sa.String(8)),
        ("base_asset", sa.String(20)),
        ("quote_asset", sa.String(8)),
        ("trading_rule_id", sa.String(36)),
        ("trading_rule_version", sa.Integer()),
    ):
        op.add_column("paper_fills", sa.Column(name, column, nullable=True))

    op.create_index(
        "uq_paper_fills_id_order_quote", "paper_fills",
        ["id", "order_id", "quote_asset"], unique=True,
    )
    op.create_index(
        "uq_paper_fills_id_order_base", "paper_fills",
        ["id", "order_id", "base_asset"], unique=True,
    )

    op.add_column("ledger_entries", sa.Column("order_id", sa.String(36), nullable=True))
    op.add_column("ledger_entries", sa.Column("fill_id", sa.String(36), nullable=True))
    op.create_index("uq_ledger_entries_fill_id", "ledger_entries", ["fill_id"], unique=True)
    op.create_index("ix_ledger_entries_order_id", "ledger_entries", ["order_id"])

    op.create_table(
        "paper_asset_movements",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("portfolio_id", sa.String(36), nullable=False),
        sa.Column("order_id", sa.String(36), nullable=False),
        sa.Column("fill_id", sa.String(36), nullable=False),
        sa.Column("asset", sa.String(20), nullable=False),
        sa.Column("amount", sa.Numeric(24, 8), nullable=False),
        sa.Column("movement_type", sa.String(24), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_paper_asset_movements_amount_positive"),
        sa.CheckConstraint("movement_type = 'FILL_BUY'", name="ck_paper_asset_movements_type"),
        sa.CheckConstraint("length(trim(asset)) > 0 AND asset = upper(asset)", name="ck_paper_asset_movements_asset_present"),
        sa.ForeignKeyConstraint(
            ["order_id", "portfolio_id"], ["paper_orders.id", "paper_orders.portfolio_id"],
            name="fk_paper_asset_movements_order_portfolio", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["fill_id", "order_id", "asset"],
            ["paper_fills.id", "paper_fills.order_id", "paper_fills.base_asset"],
            name="fk_paper_asset_movements_fill_asset", ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("fill_id", name="uq_paper_asset_movements_fill_id"),
        sa.UniqueConstraint("idempotency_key", name="uq_paper_asset_movements_idempotency_key"),
    )
    op.create_index(
        "ix_paper_asset_movements_portfolio_asset",
        "paper_asset_movements", ["portfolio_id", "asset", "created_at"],
    )

    if bind.dialect.name == "postgresql":
        op.create_foreign_key(
            "fk_paper_fills_order_identity", "paper_fills", "paper_orders",
            ["order_id", "symbol", "side", "trade_action"],
            ["id", "symbol", "side", "trade_action"], ondelete="RESTRICT",
        )
        op.create_foreign_key(
            "fk_paper_fills_rule_identity", "paper_fills", "paper_trading_rules",
            ["trading_rule_id", "trading_rule_version", "symbol", "quote_asset", "base_asset"],
            ["id", "version", "symbol", "quote_currency", "base_asset"], ondelete="RESTRICT",
        )
        op.create_check_constraint(
            "ck_paper_fills_identity_complete",
            "paper_fills",
            "(symbol IS NULL AND side IS NULL AND trade_action IS NULL AND base_asset IS NULL "
            "AND quote_asset IS NULL AND trading_rule_id IS NULL AND trading_rule_version IS NULL) OR "
            "(symbol IS NOT NULL AND side IS NOT NULL AND trade_action IS NOT NULL "
            "AND base_asset IS NOT NULL AND quote_asset IS NOT NULL "
            "AND trading_rule_id IS NOT NULL AND trading_rule_version IS NOT NULL)",
        )
        op.create_check_constraint(
            "ck_ledger_entries_paper_settlement_shape", "ledger_entries",
            "(order_id IS NULL AND fill_id IS NULL AND entry_type IN ('INITIAL_DEPOSIT', 'DEPOSIT', 'WITHDRAWAL')) OR "
            "(order_id IS NOT NULL AND fill_id IS NOT NULL AND entry_type = 'PAPER_BUY_SETTLEMENT' "
            "AND amount < 0 AND currency = 'USDT')",
        )
        op.create_foreign_key(
            "fk_ledger_entries_fill_order_quote", "ledger_entries", "paper_fills",
            ["fill_id", "order_id", "currency"], ["id", "order_id", "quote_asset"],
            ondelete="RESTRICT",
        )
        op.create_foreign_key(
            "fk_ledger_entries_order_portfolio", "ledger_entries", "paper_orders",
            ["order_id", "portfolio_id"], ["id", "portfolio_id"], ondelete="RESTRICT",
        )
    else:
        _sqlite_triggers()

    if bind.dialect.name == "postgresql":
        _postgres_triggers()


def downgrade() -> None:
    bind = op.get_bind()
    # Abort before dropping any schema object if this foundation has acquired
    # immutable identity or economic runtime data.
    movements = bind.execute(sa.text("SELECT COUNT(*) FROM paper_asset_movements")).scalar_one()
    linked_ledger = bind.execute(
        sa.text("SELECT COUNT(*) FROM ledger_entries WHERE fill_id IS NOT NULL OR order_id IS NOT NULL")
    ).scalar_one()
    identified_fills = bind.execute(sa.text("""
        SELECT COUNT(*) FROM paper_fills
        WHERE symbol IS NOT NULL OR side IS NOT NULL OR trade_action IS NOT NULL
           OR base_asset IS NOT NULL OR quote_asset IS NOT NULL
           OR trading_rule_id IS NOT NULL OR trading_rule_version IS NOT NULL
    """)).scalar_one()
    if movements or linked_ledger or identified_fills:
        raise RuntimeError(
            "No se puede revertir 0028: existen identidades de fill o liquidaciones PAPER. "
            "Conserva y reconcilia el historial antes de revertir."
        )

    if bind.dialect.name == "sqlite":
        for name in (
            "trg_paper_asset_movements_immutable_delete",
            "trg_paper_asset_movements_immutable_update",
            "trg_paper_asset_movements_validate_insert",
            "trg_ledger_entries_paper_settlement_delete",
            "trg_ledger_entries_paper_settlement_update",
            "trg_ledger_entries_paper_settlement_insert",
            "trg_paper_fills_identity_insert",
        ):
            op.execute(f"DROP TRIGGER IF EXISTS {name}")
    else:
        op.execute("DROP TRIGGER IF EXISTS trg_paper_asset_movements_guard ON paper_asset_movements")
        op.execute("DROP FUNCTION IF EXISTS guard_paper_asset_movement()")
        op.execute("DROP TRIGGER IF EXISTS trg_ledger_entries_paper_settlement_guard ON ledger_entries")
        op.execute("DROP FUNCTION IF EXISTS guard_paper_cash_settlement()")
        op.execute("DROP TRIGGER IF EXISTS trg_paper_fills_identity_insert ON paper_fills")
        op.execute("DROP FUNCTION IF EXISTS guard_paper_fill_identity()")
        for name, table in (
            ("fk_ledger_entries_order_portfolio", "ledger_entries"),
            ("fk_ledger_entries_fill_order_quote", "ledger_entries"),
            ("ck_ledger_entries_paper_settlement_shape", "ledger_entries"),
            ("ck_paper_fills_identity_complete", "paper_fills"),
            ("fk_paper_fills_rule_identity", "paper_fills"),
            ("fk_paper_fills_order_identity", "paper_fills"),
        ):
            if name.startswith("ck_"):
                op.drop_constraint(name, table, type_="check")
            else:
                op.drop_constraint(name, table, type_="foreignkey")

    op.drop_index("ix_paper_asset_movements_portfolio_asset", table_name="paper_asset_movements")
    op.drop_table("paper_asset_movements")
    op.drop_index("ix_ledger_entries_order_id", table_name="ledger_entries")
    op.drop_index("uq_ledger_entries_fill_id", table_name="ledger_entries")
    op.drop_column("ledger_entries", "fill_id")
    op.drop_column("ledger_entries", "order_id")
    op.drop_index("uq_paper_fills_id_order_base", table_name="paper_fills")
    op.drop_index("uq_paper_fills_id_order_quote", table_name="paper_fills")
    for name in (
        "trading_rule_version", "trading_rule_id", "quote_asset",
        "base_asset", "trade_action", "side", "symbol",
    ):
        op.drop_column("paper_fills", name)
    op.drop_index("uq_paper_trading_rules_identity_snapshot", table_name="paper_trading_rules")
    op.drop_index("uq_paper_orders_id_symbol_side_action", table_name="paper_orders")
    op.drop_index("uq_paper_orders_id_portfolio", table_name="paper_orders")
