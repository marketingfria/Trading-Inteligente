"""Internal atomic cash reservation service for paper LIMIT LONG orders."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import (
    LedgerEntryModel,
    PaperCashReservationModel,
    PaperOrderModel,
    PaperTradingRuleModel,
    PortfolioModel,
)
from app.db.session import SessionLocal
from app.services.paper_cash_estimate_service import PaperCashEstimateService
from app.services.portfolio_service import PortfolioService
from app.services.paper_trading_rule_approval_service import (
    PaperTradingRuleApprovalService,
)
from app.services.paper_trading_rule_validator import (
    PaperTradingRuleValidator,
    TradingRuleValidationError,
)


class CashReservationPortfolioMissingError(Exception):
    pass


class CashReservationOrderNotFoundError(Exception):
    pass


class CashReservationOrderStateError(Exception):
    pass


class CashReservationInsufficientCashError(Exception):
    pass


class CashReservationIdempotencyConflictError(Exception):
    pass


class CashReservationAlreadyExistsError(Exception):
    pass


class CashReservationTradingRuleNotApprovedError(Exception):
    pass


class CashReservationTradingRuleValidationError(Exception):
    pass


class CashReservationTradingRuleStaleError(Exception):
    pass


@dataclass(frozen=True)
class PaperCashReservationSnapshot:
    id: UUID
    order_id: UUID
    amount: Decimal
    currency: str
    status: str
    idempotency_key: str
    cost_policy_id: UUID
    cost_policy_version: int
    notional: Decimal
    fee_allowance: Decimal
    slippage_allowance: Decimal
    trading_rule_id: UUID
    trading_rule_version: int
    tick_size: Decimal
    step_size: Decimal
    min_quantity: Decimal
    max_quantity: Decimal
    min_notional: Decimal
    created_at: datetime
    resolved_at: datetime | None


class PaperCashReservationService:
    """Reserve cash using persisted order data and a locked approved cost policy."""

    def __init__(
        self,
        session_factory: sessionmaker[Session] = SessionLocal,
        estimate_service: PaperCashEstimateService | None = None,
        trading_rule_validator: PaperTradingRuleValidator | None = None,
        max_rule_age: timedelta = timedelta(hours=24),
    ) -> None:
        if max_rule_age <= timedelta(0):
            raise ValueError("La antigüedad máxima de reglas debe ser positiva.")
        self._session_factory = session_factory
        self._estimate_service = estimate_service or PaperCashEstimateService(session_factory)
        self._portfolio_service = PortfolioService(session_factory)
        self._trading_rule_validator = trading_rule_validator or PaperTradingRuleValidator()
        self._max_rule_age = max_rule_age

    def reserve(
        self, order_id: UUID, *, idempotency_key: str
    ) -> PaperCashReservationSnapshot:
        key = idempotency_key.strip()
        if not key or len(key) > 128:
            raise ValueError("La clave idempotente debe tener entre 1 y 128 caracteres.")

        try:
            with self._session_factory.begin() as session:
                portfolio = session.scalar(
                    select(PortfolioModel)
                    .where(PortfolioModel.singleton_key == 1)
                    .with_for_update()
                )
                if portfolio is None:
                    raise CashReservationPortfolioMissingError

                order = session.scalar(
                    select(PaperOrderModel)
                    .where(
                        PaperOrderModel.id == str(order_id),
                        PaperOrderModel.portfolio_id == portfolio.id,
                    )
                    .with_for_update()
                )
                if order is None:
                    raise CashReservationOrderNotFoundError

                prior_by_key = session.scalar(
                    select(PaperCashReservationModel)
                    .where(PaperCashReservationModel.idempotency_key == key)
                    .with_for_update()
                )
                if prior_by_key is not None:
                    if prior_by_key.order_id != order.id:
                        raise CashReservationIdempotencyConflictError
                    return self._snapshot(prior_by_key)

                existing_for_order = session.scalar(
                    select(PaperCashReservationModel)
                    .where(PaperCashReservationModel.order_id == order.id)
                    .with_for_update()
                )
                if existing_for_order is not None:
                    raise CashReservationAlreadyExistsError

                if order.status != "AWAITING_PRICE":
                    raise CashReservationOrderStateError(
                        "Solo se reservan órdenes pendientes de precio."
                    )

                estimate = self._estimate_service.estimate_in_session(
                    session,
                    order_id,
                    portfolio=portfolio,
                    order=order,
                )

                rule_rows = session.scalars(
                    select(PaperTradingRuleModel)
                    .where(
                        PaperTradingRuleModel.symbol == order.symbol,
                        PaperTradingRuleModel.quote_currency == "USDT",
                        PaperTradingRuleModel.status == "APPROVED",
                    )
                    .with_for_update()
                ).all()
                if len(rule_rows) != 1:
                    raise CashReservationTradingRuleNotApprovedError(
                        "No existe una única regla de mercado APPROVED para el símbolo."
                    )
                rule = rule_rows[0]
                captured_at = self._utc(rule.captured_at)
                rule_age = datetime.now(timezone.utc) - captured_at
                if rule_age < timedelta(seconds=-2) or rule_age > self._max_rule_age:
                    raise CashReservationTradingRuleStaleError(
                        "La captura de reglas de mercado es futura o demasiado antigua."
                    )
                try:
                    rule_snapshot = PaperTradingRuleApprovalService._snapshot(rule)
                    self._trading_rule_validator.validate(order, rule_snapshot)
                except TradingRuleValidationError as exc:
                    raise CashReservationTradingRuleValidationError(
                        "La orden no cumple las reglas de mercado aprobadas."
                    ) from exc

                ledger_value = session.scalar(
                    select(func.coalesce(func.sum(LedgerEntryModel.amount), 0)).where(
                        LedgerEntryModel.portfolio_id == portfolio.id
                    )
                )
                ledger_cash = Decimal(str(ledger_value or 0))
                reserved_cash = self._portfolio_service._active_reserved_cash(
                    session, portfolio
                )
                available_cash = ledger_cash - reserved_cash
                if estimate.required_cash > available_cash:
                    raise CashReservationInsufficientCashError(
                        "El efectivo disponible no cubre el nominal y los costes estimados."
                    )

                now = datetime.now(timezone.utc)
                reservation = PaperCashReservationModel(
                    id=str(uuid4()),
                    portfolio_id=portfolio.id,
                    order_id=order.id,
                    cost_policy_id=str(estimate.policy_id),
                    cost_policy_version=estimate.policy_version,
                    notional=estimate.notional,
                    fee_allowance=estimate.fee_allowance,
                    slippage_allowance=estimate.slippage_allowance,
                    trading_rule_id=rule.id,
                    trading_rule_version=rule.version,
                    tick_size=rule.tick_size,
                    step_size=rule.step_size,
                    min_quantity=rule.min_quantity,
                    max_quantity=rule.max_quantity,
                    min_notional=rule.min_notional,
                    amount=estimate.required_cash,
                    currency=estimate.quote_currency,
                    status="ACTIVE",
                    idempotency_key=key,
                    created_at=now,
                    resolved_at=None,
                )
                session.add(reservation)
                session.flush()
                return self._snapshot(reservation)
        except IntegrityError as exc:
            raise CashReservationIdempotencyConflictError(
                "Conflicto de unicidad al reservar efectivo; consulta el estado y reintenta."
            ) from exc

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _snapshot(
        reservation: PaperCashReservationModel,
    ) -> PaperCashReservationSnapshot:
        if (
            reservation.cost_policy_id is None
            or reservation.cost_policy_version is None
            or reservation.notional is None
            or reservation.fee_allowance is None
            or reservation.slippage_allowance is None
            or reservation.trading_rule_id is None
            or reservation.trading_rule_version is None
            or reservation.tick_size is None
            or reservation.step_size is None
            or reservation.min_quantity is None
            or reservation.max_quantity is None
            or reservation.min_notional is None
        ):
            raise RuntimeError("La reserva no contiene una instantánea completa de costes.")
        return PaperCashReservationSnapshot(
            id=UUID(reservation.id),
            order_id=UUID(reservation.order_id),
            amount=reservation.amount,
            currency=reservation.currency,
            status=reservation.status,
            idempotency_key=reservation.idempotency_key,
            cost_policy_id=UUID(reservation.cost_policy_id),
            cost_policy_version=reservation.cost_policy_version,
            notional=reservation.notional,
            fee_allowance=reservation.fee_allowance,
            slippage_allowance=reservation.slippage_allowance,
            trading_rule_id=UUID(reservation.trading_rule_id),
            trading_rule_version=reservation.trading_rule_version,
            tick_size=reservation.tick_size,
            step_size=reservation.step_size,
            min_quantity=reservation.min_quantity,
            max_quantity=reservation.max_quantity,
            min_notional=reservation.min_notional,
            created_at=reservation.created_at,
            resolved_at=reservation.resolved_at,
        )


paper_cash_reservation_service = PaperCashReservationService()
