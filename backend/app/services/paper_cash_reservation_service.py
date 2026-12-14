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
    PaperCashReservationMovementModel,
    PaperCashReservationStateModel,
    PaperOrderLifecycleModel,
    PaperOrderModel,
    PaperTradingRuleModel,
    PortfolioModel,
)
from app.services.paper_cash_estimate_service import PaperCashEstimateService
from app.services.portfolio_service import PortfolioService
from app.services.paper_trading_rule_approval_service import (
    PaperTradingRuleApprovalService,
)
from app.services.paper_trading_rule_validator import (
    PaperTradingRuleValidator,
    TradingRuleValidationError,
)
from app.services.percent_price_reference_selector import PercentPriceReferenceSelector
from app.services.percent_price_evaluator import PercentPriceEvaluator


class CashReservationPortfolioMissingError(Exception):
    pass


class CashReservationOrderNotFoundError(Exception):
    pass


class CashReservationOrderStateError(Exception):
    pass


class CashReservationInsufficientCashError(Exception):
    pass

class CashReservationLedgerInvariantError(Exception):
    """Raised when the virtual ledger cannot safely back a new reservation."""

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


class CashReservationPercentPriceError(Exception):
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
    min_price: Decimal | None
    max_price: Decimal | None
    created_at: datetime
    resolved_at: datetime | None
    percent_price_evidence: dict | None


class PaperCashReservationService:
    """Reserve cash using persisted order data and a locked approved cost policy."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        estimate_service: PaperCashEstimateService | None = None,
        trading_rule_validator: PaperTradingRuleValidator | None = None,
        max_rule_age: timedelta = timedelta(hours=24),
        percent_price_selector: PercentPriceReferenceSelector | None = None,
        percent_price_evaluator: PercentPriceEvaluator | None = None,
    ) -> None:
        if session_factory is None:
            raise ValueError("Se requiere una fábrica de sesiones para reservar efectivo PAPER.")
        if max_rule_age <= timedelta(0):
            raise ValueError("La antigüedad máxima de reglas debe ser positiva.")
        self._session_factory = session_factory
        self._estimate_service = estimate_service or PaperCashEstimateService(session_factory)
        self._portfolio_service = PortfolioService(session_factory)
        self._trading_rule_validator = trading_rule_validator or PaperTradingRuleValidator()
        self._max_rule_age = max_rule_age
        self._percent_price_selector = percent_price_selector or PercentPriceReferenceSelector()
        self._percent_price_evaluator = percent_price_evaluator or PercentPriceEvaluator()

    def reserve(
        self, order_id: UUID, *, idempotency_key: str
    ) -> PaperCashReservationSnapshot:
        key = idempotency_key.strip()
        if not key or len(key) > 128:
            raise ValueError("La clave idempotente debe tener entre 1 y 128 caracteres.")

        # Read detached snapshots first. Any network request happens after this
        # session closes and before portfolio/order locks are acquired.
        with self._session_factory() as pre_session:
            pre_order = pre_session.get(PaperOrderModel, str(order_id))
            if pre_order is None:
                raise CashReservationOrderNotFoundError
            prior_by_key = pre_session.scalar(
                select(PaperCashReservationModel).where(
                    PaperCashReservationModel.idempotency_key == key
                )
            )
            if prior_by_key is not None:
                if prior_by_key.order_id != pre_order.id:
                    raise CashReservationIdempotencyConflictError
                return self._snapshot(prior_by_key)
            existing_for_order = pre_session.scalar(
                select(PaperCashReservationModel).where(
                    PaperCashReservationModel.order_id == pre_order.id
                )
            )
            if existing_for_order is not None:
                raise CashReservationAlreadyExistsError
            pre_rule_rows = pre_session.scalars(
                select(PaperTradingRuleModel).where(
                    PaperTradingRuleModel.symbol == pre_order.symbol,
                    PaperTradingRuleModel.quote_currency == "USDT",
                    PaperTradingRuleModel.status == "APPROVED",
                )
            ).all()
            if len(pre_rule_rows) > 1:
                raise CashReservationTradingRuleNotApprovedError(
                    "Existe más de una regla de mercado APPROVED para el símbolo."
                )
            pre_lifecycle = pre_session.scalar(
                select(PaperOrderLifecycleModel).where(
                    PaperOrderLifecycleModel.order_id == pre_order.id
                )
            )
            if pre_lifecycle is None:
                raise CashReservationOrderStateError(
                    "La orden no tiene una proyección de lifecycle verificable."
                )
            pre_rule = (
                PaperTradingRuleApprovalService._snapshot(pre_rule_rows[0])
                if pre_rule_rows else None
            )
            order_snapshot = (
                pre_order.symbol, pre_order.side, pre_order.order_type,
                pre_order.quantity, pre_order.limit_price,
            )
            lifecycle_snapshot = (
                pre_lifecycle.id, pre_lifecycle.status, pre_lifecycle.version,
            )

        percent_price_evidence = None
        has_percent_price = (
            pre_rule is not None and pre_rule.percent_price_multiplier_up is not None
        )
        if has_percent_price:
            try:
                reference = self._percent_price_selector.get_reference(
                    pre_rule.symbol,
                    avg_price_mins=pre_rule.percent_price_avg_price_mins,
                )
            except Exception as exc:
                raise CashReservationPercentPriceError(
                    "No se pudo obtener una referencia PERCENT_PRICE verificable."
                ) from exc
            evaluation_time = datetime.now(timezone.utc)
            evaluation = self._percent_price_evaluator.evaluate(
                rule=pre_rule,
                reference=reference,
                order_price=pre_order.limit_price,
                now=evaluation_time,
            )
            percent_price_evidence = {
                "applicable": True,
                "rule_id": str(pre_rule.id),
                "rule_version": pre_rule.version,
                "symbol": pre_rule.symbol,
                "source": reference.source,
                "interval_minutes": reference.interval_minutes,
                "reference_price": str(reference.price),
                "source_timestamp": reference.source_timestamp.isoformat(),
                "received_at": reference.received_at.isoformat(),
                "lower_bound": str(evaluation.lower_bound) if evaluation.lower_bound is not None else None,
                "upper_bound": str(evaluation.upper_bound) if evaluation.upper_bound is not None else None,
                "order_price": str(pre_order.limit_price),
                "accepted": evaluation.accepted,
                "reason": evaluation.reason,
                "evaluated_at": evaluation.evaluated_at.isoformat(),
                "metadata": reference.metadata,
            }
            if not evaluation.accepted:
                raise CashReservationPercentPriceError(
                    f"El filtro PERCENT_PRICE rechazó la orden: {evaluation.reason}."
                )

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

                lifecycle = session.scalar(
                    select(PaperOrderLifecycleModel)
                    .where(PaperOrderLifecycleModel.order_id == order.id)
                    .with_for_update()
                )
                if lifecycle is None or lifecycle.status != "AWAITING_PRICE":
                    raise CashReservationOrderStateError(
                        "Solo se reservan órdenes AWAITING_PRICE según su lifecycle."
                    )
                current_lifecycle_snapshot = (
                    lifecycle.id, lifecycle.status, lifecycle.version,
                )
                if current_lifecycle_snapshot != lifecycle_snapshot:
                    raise CashReservationOrderStateError(
                        "El lifecycle cambió durante la consulta; vuelve a intentarlo."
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
                current_order_snapshot = (
                    order.symbol, order.side, order.order_type,
                    order.quantity, order.limit_price,
                )
                if current_order_snapshot != order_snapshot:
                    raise CashReservationPercentPriceError(
                        "La orden cambió mientras se consultaba la referencia; reintenta."
                    )
                if pre_rule is None:
                    raise CashReservationPercentPriceError(
                        "Apareció una regla aprobada después de la prelectura; reintenta."
                    )
                current_rule_snapshot = PaperTradingRuleApprovalService._snapshot(rule)
                if (
                    current_rule_snapshot.id != pre_rule.id
                    or current_rule_snapshot.version != pre_rule.version
                    or current_rule_snapshot.symbol != pre_rule.symbol
                    or current_rule_snapshot.status != "APPROVED"
                    or current_rule_snapshot.validation_status != pre_rule.validation_status
                    or current_rule_snapshot.percent_price_multiplier_up != pre_rule.percent_price_multiplier_up
                    or current_rule_snapshot.percent_price_multiplier_down != pre_rule.percent_price_multiplier_down
                    or current_rule_snapshot.percent_price_avg_price_mins != pre_rule.percent_price_avg_price_mins
                    or current_rule_snapshot.min_price != pre_rule.min_price
                    or current_rule_snapshot.max_price != pre_rule.max_price
                    or current_rule_snapshot.captured_at != pre_rule.captured_at
                ):
                    raise CashReservationPercentPriceError(
                        "La regla de mercado cambió durante la consulta; no se crea la reserva."
                    )
                captured_at = self._utc(rule.captured_at)
                rule_age = datetime.now(timezone.utc) - captured_at
                if rule_age < timedelta(seconds=-2) or rule_age > self._max_rule_age:
                    raise CashReservationTradingRuleStaleError(
                        "La captura de reglas de mercado es futura o demasiado antigua."
                    )
                try:
                    rule_snapshot = PaperTradingRuleApprovalService._snapshot(rule)
                    self._trading_rule_validator.validate(
                        order, rule_snapshot, percent_price_validated=has_percent_price
                    )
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
                self._validate_ledger_for_new_reservation(
                    session, portfolio, ledger_cash=ledger_cash,
                    reserved_cash=reserved_cash,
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
                    min_price=rule.min_price,
                    max_price=rule.max_price,
                    percent_price_evidence=percent_price_evidence,
                    amount=estimate.required_cash,
                    currency=estimate.quote_currency,
                    status="ACTIVE",
                    idempotency_key=key,
                    created_at=now,
                    resolved_at=None,
                )
                session.add(reservation)
                session.flush()

                existing_state = session.scalar(
                    select(PaperCashReservationStateModel)
                    .where(PaperCashReservationStateModel.reservation_id == reservation.id)
                    .with_for_update()
                )
                if existing_state is not None:
                    raise CashReservationLedgerInvariantError(
                        "Ya existe una proyección para una reserva recién creada."
                    )
                session.add(PaperCashReservationMovementModel(
                    id=str(uuid4()), reservation_id=reservation.id, order_id=order.id,
                    movement_sequence=1, movement_type="RESERVED",
                    amount=reservation.amount, currency=reservation.currency,
                    fill_id=None, execution_event_id=None,
                    idempotency_key=f"reserve:{reservation.id}:initial",
                    reason="Reserva inicial de efectivo para orden PAPER; no autoriza ejecución.",
                    created_at=now,
                ))
                session.add(PaperCashReservationStateModel(
                    id=str(uuid4()), reservation_id=reservation.id,
                    status="ACTIVE", remaining_amount=reservation.amount,
                    version=1, updated_at=now,
                ))
                session.flush()
                return self._snapshot(reservation)
        except IntegrityError as exc:
            raise CashReservationIdempotencyConflictError(
                "Conflicto de unicidad al reservar efectivo; consulta el estado y reintenta."
            ) from exc

    @staticmethod
    def _validate_ledger_for_new_reservation(
        session: Session,
        portfolio: PortfolioModel,
        *,
        ledger_cash: Decimal,
        reserved_cash: Decimal,
    ) -> None:
        entries = session.scalars(
            select(LedgerEntryModel)
            .where(LedgerEntryModel.portfolio_id == portfolio.id)
            .order_by(LedgerEntryModel.created_at, LedgerEntryModel.id)
        ).all()
        initial_entries = [
            entry for entry in entries if entry.entry_type == "INITIAL_DEPOSIT"
        ]
        if len(initial_entries) != 1 or initial_entries[0].amount != portfolio.initial_balance:
            raise CashReservationLedgerInvariantError(
                "El asiento inicial no coincide con la cartera; se bloquea la nueva reserva."
            )

        running_balance = Decimal("0")
        for entry in entries:
            if entry.currency != portfolio.currency:
                raise CashReservationLedgerInvariantError(
                    "El libro contiene una moneda incompatible; se bloquea la nueva reserva."
                )
            if entry.entry_type in {"INITIAL_DEPOSIT", "DEPOSIT"}:
                valid_sign = entry.amount > 0
            elif entry.entry_type == "WITHDRAWAL":
                valid_sign = entry.amount < 0
            else:
                valid_sign = False
            if not valid_sign:
                raise CashReservationLedgerInvariantError(
                    "El libro contiene un asiento de tipo o signo inválido; "
                    "se bloquea la nueva reserva."
                )
            running_balance += entry.amount
            if running_balance < 0:
                raise CashReservationLedgerInvariantError(
                    "El libro registra saldo negativo; se bloquea la nueva reserva."
                )

        if running_balance != ledger_cash or reserved_cash < 0 or reserved_cash > ledger_cash:
            raise CashReservationLedgerInvariantError(
                "El saldo contable y las reservas activas no concuerdan; "
                "se bloquea la nueva reserva."
            )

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
            min_price=reservation.min_price,
            max_price=reservation.max_price,
            created_at=reservation.created_at,
            resolved_at=reservation.resolved_at,
            percent_price_evidence=reservation.percent_price_evidence,
        )

