from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, JSON, LargeBinary, Numeric, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class PortfolioModel(Base):
    __tablename__ = "portfolios"
    __table_args__ = (UniqueConstraint("singleton_key", name="uq_portfolios_singleton_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    singleton_key: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    initial_balance: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    ledger: Mapped[list["LedgerEntryModel"]] = relationship(
        back_populates="portfolio", cascade="all, delete-orphan", order_by="LedgerEntryModel.created_at"
    )


class LedgerEntryModel(Base):
    __tablename__ = "ledger_entries"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_ledger_entries_idempotency_key"),
        UniqueConstraint("fill_id", name="uq_ledger_entries_fill_id"),
        ForeignKeyConstraint(["order_id", "portfolio_id"], ["paper_orders.id", "paper_orders.portfolio_id"], name="fk_ledger_entries_order_portfolio", ondelete="RESTRICT"),
        ForeignKeyConstraint(["fill_id", "order_id", "currency"], ["paper_fill_identity.fill_id", "paper_fill_identity.order_id", "paper_fill_identity.quote_asset"], name="fk_ledger_entries_fill_order_quote", ondelete="RESTRICT"),
        CheckConstraint(
            "(order_id IS NULL AND fill_id IS NULL AND entry_type IN ('INITIAL_DEPOSIT', 'DEPOSIT', 'WITHDRAWAL')) OR "
            "(order_id IS NOT NULL AND fill_id IS NOT NULL AND entry_type = 'PAPER_BUY_SETTLEMENT' AND amount < 0 AND currency = 'USDT')",
            name="ck_ledger_entries_paper_settlement_shape",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    portfolio_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False, index=True
    )
    order_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    fill_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    entry_type: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    description: Mapped[str] = mapped_column(String(240), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    portfolio: Mapped[PortfolioModel] = relationship(back_populates="ledger")


class RiskAssessmentModel(Base):
    __tablename__ = "risk_assessments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    request_payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    result_payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False, default="INFORMATIONAL_ONLY")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class PaperPositionModel(Base):
    """Persisted paper position record; new writes must pass through PaperPositionService."""

    __tablename__ = "paper_positions"
    __table_args__ = (
        CheckConstraint("side IN ('LONG', 'SHORT')", name="ck_paper_positions_side"),
        CheckConstraint("status IN ('OPEN', 'CLOSED')", name="ck_paper_positions_status"),
        CheckConstraint("quantity > 0", name="ck_paper_positions_quantity_positive"),
        CheckConstraint("entry_price > 0", name="ck_paper_positions_entry_positive"),
        CheckConstraint("notional_usdt >= 0", name="ck_paper_positions_notional_nonnegative"),
        UniqueConstraint("idempotency_key", name="uq_paper_positions_idempotency_key"),
        UniqueConstraint("close_idempotency_key", name="uq_paper_positions_close_idempotency_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    portfolio_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False, index=True
    )
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    entry_price: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    stop_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    notional_usdt: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    close_idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="OPEN", index=True)
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PositionAuditModel(Base):
    __tablename__ = "position_audits"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_position_audits_idempotency_key"),
        CheckConstraint("action IN ('OPEN', 'CLOSE')", name="ck_position_audits_action"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    position_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("paper_positions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class PaperOrderModel(Base):
    """Non-executable paper order intent awaiting a future verified market price."""

    __tablename__ = "paper_orders"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_paper_orders_idempotency_key"),
        CheckConstraint("side IN ('LONG', 'SHORT')", name="ck_paper_orders_side"),
        CheckConstraint("trade_action IS NULL OR trade_action IN ('BUY', 'SELL')", name="ck_paper_orders_trade_action"),
        CheckConstraint("order_type IN ('MARKET', 'LIMIT')", name="ck_paper_orders_type"),
        CheckConstraint("status IN ('AWAITING_PRICE', 'CANCELLED')", name="ck_paper_orders_status"),
        CheckConstraint("quantity > 0", name="ck_paper_orders_quantity_positive"),
        CheckConstraint("stop_price > 0", name="ck_paper_orders_stop_positive"),
        CheckConstraint("limit_price IS NULL OR limit_price > 0", name="ck_paper_orders_limit_positive"),
        Index("uq_paper_orders_id_portfolio", "id", "portfolio_id", unique=True),
        Index("uq_paper_orders_id_symbol_side_action", "id", "symbol", "side", "trade_action", unique=True),
        CheckConstraint(
            "(order_type = 'MARKET' AND limit_price IS NULL) OR "
            "(order_type = 'LIMIT' AND limit_price IS NOT NULL)",
            name="ck_paper_orders_limit_type_consistency",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    portfolio_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False, index=True
    )
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    trade_action: Mapped[str | None] = mapped_column(String(8), nullable=True)
    order_type: Mapped[str] = mapped_column(String(8), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    limit_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    stop_price: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="AWAITING_PRICE", index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PaperOrderEventModel(Base):
    __tablename__ = "paper_order_events"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_paper_order_events_idempotency_key"),
        CheckConstraint("action IN ('CREATED', 'CANCELLED')", name="ck_paper_order_events_action"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("paper_orders.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class MarketQuoteModel(Base):
    """Validated read-only market snapshot; never represents an executable order."""

    __tablename__ = "market_quotes"
    __table_args__ = (
        UniqueConstraint("symbol", "provider", "source_event_at", name="uq_market_quotes_source_event"),
        CheckConstraint("bid_price > 0", name="ck_market_quotes_bid_positive"),
        CheckConstraint("ask_price > 0", name="ck_market_quotes_ask_positive"),
        CheckConstraint("last_price > 0", name="ck_market_quotes_last_positive"),
        CheckConstraint("bid_price <= ask_price", name="ck_market_quotes_spread_valid"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    bid_price: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    ask_price: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    last_price: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    source_event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PaperOrderEvaluationModel(Base):
    """Append-only pre-trade evaluation record; never represents a fill."""

    __tablename__ = "paper_order_evaluations"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_paper_order_evaluations_idempotency_key"),
        CheckConstraint(
            "decision IN ('WAITING_FOR_FEED', 'WAITING_FOR_PRICE', 'LIMIT_NOT_MET', "
            "'BLOCKED_RISK_POLICY', 'CANCELLED')",
            name="ck_paper_order_evaluations_decision",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("paper_orders.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )



class PaperCostPolicyModel(Base):
    """Versioned internal fee/slippage assumptions; new rows default to non-approved."""

    __tablename__ = "paper_cost_policies"
    __table_args__ = (
        UniqueConstraint(
            "symbol", "version", name="uq_paper_cost_policies_symbol_version"
        ),
        CheckConstraint("version > 0", name="ck_paper_cost_policies_version_positive"),
        CheckConstraint(
            "fee_rate >= 0 AND fee_rate < 1",
            name="ck_paper_cost_policies_fee_rate_range",
        ),
        CheckConstraint(
            "slippage_buffer_rate >= 0 AND slippage_buffer_rate < 1",
            name="ck_paper_cost_policies_slippage_rate_range",
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'APPROVED', 'RETIRED')",
            name="ck_paper_cost_policies_status",
        ),
        CheckConstraint(
            "(status = 'DRAFT' AND approved_at IS NULL AND approved_by IS NULL AND approval_reason IS NULL) OR "
            "(status IN ('APPROVED', 'RETIRED') AND approved_at IS NOT NULL "
            "AND approved_by IS NOT NULL AND length(trim(approved_by)) > 0 "
            "AND approval_reason IS NOT NULL AND length(trim(approval_reason)) > 0)",
            name="ck_paper_cost_policies_approval_audit",
        ),
        Index(
            "uq_paper_cost_policies_one_approved_per_market",
            "symbol",
            "quote_currency",
            unique=True,
            sqlite_where=text("status = 'APPROVED'"),
            postgresql_where=text("status = 'APPROVED'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    quote_currency: Mapped[str] = mapped_column(String(8), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    fee_rate: Mapped[Decimal] = mapped_column(Numeric(12, 10), nullable=False)
    slippage_buffer_rate: Mapped[Decimal] = mapped_column(Numeric(12, 10), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="DRAFT")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    approval_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)


class PaperTradingRuleModel(Base):
    """Versioned, auditable Spot market filters; new records are never approved by default."""

    __tablename__ = "paper_trading_rules"
    __table_args__ = (
        UniqueConstraint(
            "symbol", "quote_currency", "version",
            name="uq_paper_trading_rules_market_version",
        ),
        Index("uq_paper_trading_rules_identity_snapshot", "id", "version", "symbol", "quote_currency", "base_asset", unique=True),
        CheckConstraint("version > 0", name="ck_paper_trading_rules_version_positive"),
        CheckConstraint("tick_size > 0", name="ck_paper_trading_rules_tick_positive"),
        CheckConstraint("(min_price IS NULL AND max_price IS NULL) OR (min_price IS NOT NULL AND min_price >= 0 AND max_price IS NOT NULL AND max_price >= 0 AND (max_price = 0 OR min_price <= max_price))", name="ck_paper_trading_rules_price_range"),
        CheckConstraint("step_size > 0", name="ck_paper_trading_rules_step_positive"),
        CheckConstraint("min_quantity > 0", name="ck_paper_trading_rules_min_quantity_positive"),
        CheckConstraint("max_quantity >= min_quantity", name="ck_paper_trading_rules_quantity_range"),
        CheckConstraint("min_notional > 0", name="ck_paper_trading_rules_min_notional_positive"),
        CheckConstraint(
            "(percent_price_multiplier_up IS NULL AND percent_price_multiplier_down IS NULL AND percent_price_avg_price_mins IS NULL) OR "
            "(percent_price_multiplier_up IS NOT NULL AND percent_price_multiplier_up > 0 "
            "AND percent_price_multiplier_down IS NOT NULL AND percent_price_multiplier_down > 0 "
            "AND percent_price_avg_price_mins IS NOT NULL AND percent_price_avg_price_mins >= 0)",
            name="ck_paper_trading_rules_percent_price_snapshot",
        ),
        CheckConstraint("validation_status IN ('PENDING', 'VALIDATED')", name="ck_paper_trading_rules_validation_status"),
        CheckConstraint(
            "status IN ('DRAFT', 'APPROVED', 'RETIRED')",
            name="ck_paper_trading_rules_status",
        ),
        CheckConstraint(
            "(status = 'DRAFT' AND approved_at IS NULL AND approved_by IS NULL AND approval_reason IS NULL) OR "
            "(status IN ('APPROVED', 'RETIRED') AND approved_at IS NOT NULL "
            "AND approved_by IS NOT NULL AND length(trim(approved_by)) > 0 "
            "AND approval_reason IS NOT NULL AND length(trim(approval_reason)) > 0)",
            name="ck_paper_trading_rules_approval_audit",
        ),
        Index(
            "uq_paper_trading_rules_one_approved_per_market",
            "symbol", "quote_currency", unique=True,
            sqlite_where=text("status = 'APPROVED'"),
            postgresql_where=text("status = 'APPROVED'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    quote_currency: Mapped[str] = mapped_column(String(8), nullable=False)
    # Nullable only for historical rows that predate authoritative asset identity.
    base_asset: Mapped[str | None] = mapped_column(String(20), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    source_reference: Mapped[str] = mapped_column(String(500), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    tick_size: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    # Nullable only for historical rules captured before PRICE_FILTER bounds were modeled.
    min_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    max_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    step_size: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    min_quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    max_quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    min_notional: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    percent_price_multiplier_up: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    percent_price_multiplier_down: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    percent_price_avg_price_mins: Mapped[int | None] = mapped_column(Integer, nullable=True)
    validation_status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="DRAFT")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    approval_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)


class PercentPriceRuleValidationModel(Base):
    """Append-only evidence that a captured PERCENT_PRICE rule passed live-source validation."""

    __tablename__ = "percent_price_rule_validations"
    __table_args__ = (
        UniqueConstraint(
            "rule_id", "rule_version",
            name="uq_percent_price_rule_validations_rule_version",
        ),
        CheckConstraint(
            "source IN ('BINANCE_REFERENCE_PRICE', 'BINANCE_AVERAGE_PRICE', "
            "'BINANCE_AGG_TRADES_VWAP', 'BINANCE_LAST_TRADE')",
            name="ck_percent_price_rule_validations_source",
        ),
        CheckConstraint("reference_price > 0", name="ck_percent_price_validation_price_positive"),
        CheckConstraint(
            "interval_minutes IS NULL OR interval_minutes >= 0",
            name="ck_percent_price_validation_interval",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    rule_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("paper_trading_rules.id", ondelete="RESTRICT"), nullable=False
    )
    rule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    interval_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reference_price: Mapped[Decimal] = mapped_column(Numeric(24, 12), nullable=False)
    source_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    metadata_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class PaperCashReservationModel(Base):
    """Cash reserved for a paper order; separate from the append-only cash ledger."""

    __tablename__ = "paper_cash_reservations"
    __table_args__ = (
        UniqueConstraint("order_id", name="uq_paper_cash_reservations_order_id"),
        UniqueConstraint("idempotency_key", name="uq_paper_cash_reservations_idempotency_key"),
        Index("uq_paper_cash_reservations_id_order", "id", "order_id", unique=True),
        CheckConstraint("amount > 0", name="ck_paper_cash_reservations_amount_positive"),
        CheckConstraint(
            "status IN ('ACTIVE', 'RELEASED', 'CONSUMED')",
            name="ck_paper_cash_reservations_status",
        ),
        CheckConstraint(
            "(status = 'ACTIVE' AND resolved_at IS NULL) OR "
            "(status IN ('RELEASED', 'CONSUMED') AND resolved_at IS NOT NULL)",
            name="ck_paper_cash_reservations_resolution",
        ),
        CheckConstraint(
            "(cost_policy_id IS NULL AND cost_policy_version IS NULL AND notional IS NULL "
            "AND fee_allowance IS NULL AND slippage_allowance IS NULL) OR "
            "(cost_policy_id IS NOT NULL AND cost_policy_version IS NOT NULL AND cost_policy_version > 0 "
            "AND notional IS NOT NULL AND notional > 0 AND fee_allowance IS NOT NULL AND fee_allowance >= 0 "
            "AND slippage_allowance IS NOT NULL AND slippage_allowance >= 0 "
            "AND amount = notional + fee_allowance + slippage_allowance)",
            name="ck_paper_cash_reservations_cost_snapshot",
        ),
        CheckConstraint(
            "(trading_rule_id IS NULL AND trading_rule_version IS NULL AND tick_size IS NULL "
            "AND step_size IS NULL AND min_quantity IS NULL AND max_quantity IS NULL AND min_notional IS NULL AND min_price IS NULL AND max_price IS NULL) OR "
            "(trading_rule_id IS NOT NULL AND trading_rule_version IS NOT NULL AND trading_rule_version > 0 "
            "AND tick_size IS NOT NULL AND tick_size > 0 AND step_size IS NOT NULL AND step_size > 0 "
            "AND min_quantity IS NOT NULL AND min_quantity > 0 AND max_quantity IS NOT NULL "
            "AND max_quantity >= min_quantity AND min_notional IS NOT NULL AND min_notional > 0 "
            "AND min_price IS NOT NULL AND min_price >= 0 AND max_price IS NOT NULL AND max_price >= 0 AND (max_price = 0 OR min_price <= max_price))",
            name="ck_paper_cash_reservations_trading_rule_snapshot",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    portfolio_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False, index=True
    )
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("paper_orders.id", ondelete="RESTRICT"), nullable=False
    )
    cost_policy_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("paper_cost_policies.id", ondelete="RESTRICT"), nullable=True
    )
    cost_policy_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notional: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    fee_allowance: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    slippage_allowance: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    trading_rule_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("paper_trading_rules.id", ondelete="RESTRICT"), nullable=True
    )
    trading_rule_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tick_size: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    step_size: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    min_quantity: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    max_quantity: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    min_notional: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    min_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    max_price: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    percent_price_evidence: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE", index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)



class HistoricalDatasetModel(Base):
    """Immutable, signed historical OHLCV dataset and exact raw-page evidence."""

    __tablename__ = "historical_datasets"
    __table_args__ = (
        UniqueConstraint("manifest_id", name="uq_historical_datasets_manifest_id"),
        UniqueConstraint("ingestion_id", name="uq_historical_datasets_ingestion_id"),
        CheckConstraint("bar_count > 0", name="ck_historical_datasets_bar_count_positive"),
        CheckConstraint("page_count > 0", name="ck_historical_datasets_page_count_positive"),
        CheckConstraint("length(normalized_sha256) = 64", name="ck_historical_datasets_normalized_sha256_length"),
        CheckConstraint("length(raw_payload_sha256) = 64", name="ck_historical_datasets_raw_sha256_length"),
        CheckConstraint("length(signature_b64) > 0", name="ck_historical_datasets_signature_present"),
        CheckConstraint("raw_evidence_size > 0 AND length(raw_evidence) = raw_evidence_size", name="ck_historical_datasets_raw_evidence_size"),
        CheckConstraint("requested_end > requested_start", name="ck_historical_datasets_requested_range"),
        CheckConstraint("last_open_time >= first_open_time", name="ck_historical_datasets_bar_range"),
    )

    ingestion_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    manifest_id: Mapped[str] = mapped_column(String(128), nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    market: Mapped[str] = mapped_column(String(16), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(120), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    interval: Mapped[str] = mapped_column(String(8), nullable=False)
    requested_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    requested_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    first_open_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_open_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    bar_count: Mapped[int] = mapped_column(Integer, nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False)
    normalized_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    normalizer_version: Mapped[str] = mapped_column(String(32), nullable=False)
    key_id: Mapped[str] = mapped_column(String(128), nullable=False)
    gaps_json: Mapped[list] = mapped_column(JSON, nullable=False)
    signature_b64: Mapped[str] = mapped_column(String(128), nullable=False)
    manifest_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    raw_evidence: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    raw_evidence_size: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class HistoricalOHLCVBarModel(Base):
    """OHLCV bars scoped to one immutable ingestion; decimal lexemes remain exact."""

    __tablename__ = "historical_ohlcv_bars"
    __table_args__ = (
        UniqueConstraint("ingestion_id", "open_time", name="uq_historical_ohlcv_ingestion_open_time"),
        CheckConstraint(
            "length(open) > 0 AND length(high) > 0 AND length(low) > 0 "
            "AND length(close) > 0 AND length(volume) > 0",
            name="ck_historical_ohlcv_decimal_text_present",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    ingestion_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("historical_datasets.ingestion_id", ondelete="RESTRICT"), nullable=False, index=True
    )
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False)
    open_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    close_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    open: Mapped[str] = mapped_column(String(64), nullable=False)
    high: Mapped[str] = mapped_column(String(64), nullable=False)
    low: Mapped[str] = mapped_column(String(64), nullable=False)
    close: Mapped[str] = mapped_column(String(64), nullable=False)
    volume: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

class PaperExecutionEventModel(Base):
    """Append-only state-transition and execution audit event for a paper order."""

    __tablename__ = "paper_execution_events"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_paper_execution_events_idempotency_key"),
        UniqueConstraint("id", "order_id", name="uq_paper_execution_events_id_order"),
        CheckConstraint(
            "event_type IN ('VALIDATION_PASSED', 'VALIDATION_REJECTED', 'ORDER_OPENED', "
            "'PARTIALLY_FILLED', 'FILLED', 'CANCELLED', 'EXPIRED', 'EXECUTION_BLOCKED')",
            name="ck_paper_execution_events_type",
        ),
        Index("ix_paper_execution_events_order_created", "order_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("paper_orders.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class PaperFillModel(Base):
    """Immutable simulated fill; no live exchange order or real-money settlement."""

    __tablename__ = "paper_fills"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_paper_fills_idempotency_key"),
        UniqueConstraint("order_id", "fill_sequence", name="uq_paper_fills_order_sequence"),
        Index("uq_paper_fills_id_order", "id", "order_id", unique=True),
        ForeignKeyConstraint(["execution_event_id", "order_id"], ["paper_execution_events.id", "paper_execution_events.order_id"], name="fk_paper_fills_event_order", ondelete="RESTRICT"),
        CheckConstraint("fill_sequence > 0", name="ck_paper_fills_sequence_positive"),
        CheckConstraint("quantity > 0", name="ck_paper_fills_quantity_positive"),
        CheckConstraint("price > 0", name="ck_paper_fills_price_positive"),
        CheckConstraint("quote_quantity > 0", name="ck_paper_fills_quote_quantity_positive"),
        CheckConstraint("fee_amount >= 0", name="ck_paper_fills_fee_nonnegative"),
        Index("ix_paper_fills_order_executed", "order_id", "executed_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("paper_orders.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    execution_event_id: Mapped[str] = mapped_column(String(36), nullable=False)
    source_quote_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("market_quotes.id", ondelete="RESTRICT"), nullable=True
    )
    fill_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    quote_quantity: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    fee_amount: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    fee_currency: Mapped[str] = mapped_column(String(8), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )






class PaperFillIdentityModel(Base):
    """Immutable, one-to-one market and asset identity snapshot for a PAPER fill."""

    __tablename__ = "paper_fill_identity"
    __table_args__ = (
        UniqueConstraint("fill_id", "order_id", "quote_asset", name="uq_paper_fill_identity_quote"),
        UniqueConstraint("fill_id", "order_id", "base_asset", name="uq_paper_fill_identity_base"),
        ForeignKeyConstraint(["fill_id", "order_id"], ["paper_fills.id", "paper_fills.order_id"], name="fk_paper_fill_identity_fill_order", ondelete="RESTRICT"),
        ForeignKeyConstraint(["order_id", "symbol", "side", "trade_action"], ["paper_orders.id", "paper_orders.symbol", "paper_orders.side", "paper_orders.trade_action"], name="fk_paper_fill_identity_order", ondelete="RESTRICT"),
        ForeignKeyConstraint(["trading_rule_id", "trading_rule_version", "symbol", "quote_asset", "base_asset"], ["paper_trading_rules.id", "paper_trading_rules.version", "paper_trading_rules.symbol", "paper_trading_rules.quote_currency", "paper_trading_rules.base_asset"], name="fk_paper_fill_identity_rule", ondelete="RESTRICT"),
        CheckConstraint("side = 'LONG' AND trade_action = 'BUY' AND quote_asset = 'USDT' AND base_asset <> quote_asset", name="ck_paper_fill_identity_spot_buy"),
    )

    fill_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(36), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    trade_action: Mapped[str] = mapped_column(String(8), nullable=False)
    base_asset: Mapped[str] = mapped_column(String(20), nullable=False)
    quote_asset: Mapped[str] = mapped_column(String(8), nullable=False)
    trading_rule_id: Mapped[str] = mapped_column(String(36), nullable=False)
    trading_rule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class PaperAssetMovementModel(Base):
    """Append-only base-asset movement tied to one immutable PAPER fill."""

    __tablename__ = "paper_asset_movements"
    __table_args__ = (
        UniqueConstraint("fill_id", name="uq_paper_asset_movements_fill_id"),
        UniqueConstraint("idempotency_key", name="uq_paper_asset_movements_idempotency_key"),
        ForeignKeyConstraint(["order_id", "portfolio_id"], ["paper_orders.id", "paper_orders.portfolio_id"], name="fk_paper_asset_movements_order_portfolio", ondelete="RESTRICT"),
        ForeignKeyConstraint(["fill_id", "order_id", "asset"], ["paper_fill_identity.fill_id", "paper_fill_identity.order_id", "paper_fill_identity.base_asset"], name="fk_paper_asset_movements_fill_asset", ondelete="RESTRICT"),
        CheckConstraint("movement_type = 'FILL_BUY'", name="ck_paper_asset_movements_type"),
        CheckConstraint("amount > 0", name="ck_paper_asset_movements_amount_positive"),
        CheckConstraint("length(trim(asset)) > 0", name="ck_paper_asset_movements_asset_present"),
        Index("ix_paper_asset_movements_portfolio_asset", "portfolio_id", "asset", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    portfolio_id: Mapped[str] = mapped_column(String(36), nullable=False)
    order_id: Mapped[str] = mapped_column(String(36), nullable=False)
    fill_id: Mapped[str] = mapped_column(String(36), nullable=False)
    asset: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    movement_type: Mapped[str] = mapped_column(String(16), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))



class PaperCashReservationMovementModel(Base):
    """Append-only cash reservation movement; does not itself settle a fill."""

    __tablename__ = "paper_cash_reservation_movements"
    __table_args__ = (
        UniqueConstraint(
            "reservation_id", "movement_sequence",
            name="uq_paper_cash_reservation_movements_sequence",
        ),
        UniqueConstraint(
            "idempotency_key",
            name="uq_paper_cash_reservation_movements_idempotency_key",
        ),
        ForeignKeyConstraint(
            ["reservation_id", "order_id"],
            ["paper_cash_reservations.id", "paper_cash_reservations.order_id"],
            name="fk_paper_cash_reservation_movements_reservation_order",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["fill_id", "order_id"],
            ["paper_fills.id", "paper_fills.order_id"],
            name="fk_paper_cash_reservation_movements_fill_order",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["execution_event_id", "order_id"],
            ["paper_execution_events.id", "paper_execution_events.order_id"],
            name="fk_paper_cash_reservation_movements_event_order",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "movement_type IN ('RESERVED', 'CONSUMED', 'RELEASED', 'LEGACY_CLOSED')",
            name="ck_paper_cash_reservation_movements_type",
        ),
        CheckConstraint("movement_sequence > 0", name="ck_paper_cash_reservation_movements_sequence_positive"),
        CheckConstraint("amount > 0", name="ck_paper_cash_reservation_movements_amount_positive"),
        CheckConstraint("length(currency) > 0", name="ck_paper_cash_reservation_movements_currency_present"),
        CheckConstraint("length(reason) > 0", name="ck_paper_cash_reservation_movements_reason_present"),
        CheckConstraint(
            "(movement_type IN ('RESERVED', 'LEGACY_CLOSED') AND fill_id IS NULL AND execution_event_id IS NULL) OR "
            "(movement_type = 'CONSUMED' AND fill_id IS NOT NULL AND execution_event_id IS NOT NULL) OR "
            "(movement_type = 'RELEASED' AND fill_id IS NULL AND execution_event_id IS NOT NULL)",
            name="ck_paper_cash_reservation_movements_references",
        ),
        Index(
            "uq_paper_cash_reservation_movements_reserved",
            "reservation_id",
            unique=True,
            sqlite_where=text("movement_type = 'RESERVED'"),
            postgresql_where=text("movement_type = 'RESERVED'"),
        ),
        Index(
            "uq_paper_cash_reservation_movements_fill_consumed",
            "fill_id",
            unique=True,
            sqlite_where=text("movement_type = 'CONSUMED' AND fill_id IS NOT NULL"),
            postgresql_where=text("movement_type = 'CONSUMED' AND fill_id IS NOT NULL"),
        ),
        Index(
            "uq_paper_cash_reservation_movements_event_release",
            "reservation_id", "execution_event_id",
            unique=True,
            sqlite_where=text("movement_type = 'RELEASED' AND execution_event_id IS NOT NULL"),
            postgresql_where=text("movement_type = 'RELEASED' AND execution_event_id IS NOT NULL"),
        ),
        Index(
            "ix_paper_cash_reservation_movements_order_sequence",
            "order_id", "movement_sequence",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    reservation_id: Mapped[str] = mapped_column(String(36), nullable=False)
    order_id: Mapped[str] = mapped_column(String(36), nullable=False)
    movement_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    movement_type: Mapped[str] = mapped_column(String(16), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    fill_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    execution_event_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    reason: Mapped[str] = mapped_column(String(240), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )



class PaperOrderLifecycleModel(Base):
    """Mutable lifecycle projection; execution events remain the append-only history."""

    __tablename__ = "paper_order_lifecycle"
    __table_args__ = (
        UniqueConstraint("order_id", name="uq_paper_order_lifecycle_order_id"),
        CheckConstraint(
            "status IN ('AWAITING_PRICE', 'OPEN', 'PARTIALLY_FILLED', 'FILLED', "
            "'CANCELLED', 'EXPIRED', 'REJECTED')",
            name="ck_paper_order_lifecycle_status",
        ),
        CheckConstraint("version > 0", name="ck_paper_order_lifecycle_version_positive"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("paper_orders.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class PaperCashReservationStateModel(Base):
    """Mutable reservation-state projection; movements remain the economic source of truth."""

    __tablename__ = "paper_cash_reservation_state"
    __table_args__ = (
        UniqueConstraint(
            "reservation_id", name="uq_paper_cash_reservation_state_reservation_id"
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'RESOLVED')",
            name="ck_paper_cash_reservation_state_status",
        ),
        CheckConstraint(
            "remaining_amount >= 0",
            name="ck_paper_cash_reservation_state_remaining_nonnegative",
        ),
        CheckConstraint("version > 0", name="ck_paper_cash_reservation_state_version_positive"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    reservation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("paper_cash_reservations.id", ondelete="RESTRICT", name="fk_pcr_state_reservation"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    remaining_amount: Mapped[Decimal] = mapped_column(Numeric(24, 8), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
