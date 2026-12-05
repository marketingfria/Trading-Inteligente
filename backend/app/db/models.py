from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, JSON, Numeric, String, UniqueConstraint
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
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    portfolio_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False, index=True
    )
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
    """Persisted paper position record; writes are reserved for the future execution service."""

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
        String(36), ForeignKey("paper_positions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
