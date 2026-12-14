from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.db.models import (
    LedgerEntryModel,
    PaperCashReservationModel,
    PaperCashReservationMovementModel,
    PaperCashReservationStateModel,
    PaperOrderLifecycleModel,
    PaperExecutionEventModel,
    PaperFillModel,
    PaperCostPolicyModel,
    PaperOrderEventModel,
    PaperOrderEvaluationModel,
    PaperOrderModel,
    PaperPositionModel,
    PaperTradingRuleModel,
    PortfolioModel,
    PositionAuditModel,
)
from app.schemas.reconciliation import ReconciliationIssue, ReconciliationResponse
from app.schemas.portfolio import (
    LedgerEntry,
    PortfolioResponse,
)
from trading_engine.domain_contracts import CreateVirtualPortfolio, LedgerMovement


class PortfolioAlreadyExistsError(Exception):
    pass


class PortfolioNotFoundError(Exception):
    pass


class InsufficientBalanceError(Exception):
    pass


class IdempotencyConflictError(Exception):
    pass


class PortfolioReservationInvariantError(Exception):
    pass

class PortfolioLedgerInvariantError(Exception):
    pass


class PortfolioService:
    """Transactional virtual portfolio ledger and active cash reservations."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        if session_factory is None:
            raise ValueError("session_factory es obligatorio para PortfolioService.")
        self._session_factory = session_factory

    def create(self, request: CreateVirtualPortfolio) -> PortfolioResponse:
        portfolio_id = uuid4()
        try:
            with self._session_factory.begin() as session:
                portfolio = PortfolioModel(
                    id=str(portfolio_id),
                    singleton_key=1,
                    currency=request.currency,
                    initial_balance=request.initial_balance,
                )
                session.add(portfolio)
                session.flush()
                session.add(
                    LedgerEntryModel(
                        id=str(uuid4()),
                        portfolio_id=str(portfolio_id),
                        entry_type="INITIAL_DEPOSIT",
                        amount=request.initial_balance,
                        currency=request.currency,
                        description="Capital inicial de la cartera virtual",
                        idempotency_key=f"portfolio-initial:{portfolio_id}",
                    )
                )
                session.flush()
        except IntegrityError as exc:
            raise PortfolioAlreadyExistsError from exc
        return self.get()

    def deposit(self, request: LedgerMovement) -> PortfolioResponse:
        return self._record_movement("DEPOSIT", request)

    def withdraw(self, request: LedgerMovement) -> PortfolioResponse:
        return self._record_movement("WITHDRAWAL", request)

    def _record_movement(
        self, entry_type: str, request: LedgerMovement
    ) -> PortfolioResponse:
        try:
            with self._session_factory.begin() as session:
                # All cash-changing services must lock the portfolio first.
                # Reservation creation/cancellation will use this same root lock.
                portfolio = session.scalar(
                    select(PortfolioModel)
                    .where(PortfolioModel.singleton_key == 1)
                    .with_for_update()
                )
                if portfolio is None:
                    raise PortfolioNotFoundError

                existing = session.scalar(
                    select(LedgerEntryModel).where(
                        LedgerEntryModel.idempotency_key == request.idempotency_key
                    )
                )
                signed_amount = (
                    request.amount if entry_type == "DEPOSIT" else -request.amount
                )
                if existing is not None:
                    if (
                        existing.portfolio_id != portfolio.id
                        or existing.entry_type != entry_type
                        or existing.amount != signed_amount
                        or existing.description != request.description
                    ):
                        raise IdempotencyConflictError
                    return self._response_from_session(session, portfolio)

                self._validate_ledger_invariants(session, portfolio)

                current_balance = session.scalar(
                    select(func.coalesce(func.sum(LedgerEntryModel.amount), 0)).where(
                        LedgerEntryModel.portfolio_id == portfolio.id
                    )
                )
                ledger_cash = Decimal(str(current_balance or 0))
                reserved_cash = self._active_reserved_cash(session, portfolio)
                available_cash = ledger_cash - reserved_cash
                if entry_type == "WITHDRAWAL" and request.amount > available_cash:
                    raise InsufficientBalanceError

                session.add(
                    LedgerEntryModel(
                        id=str(uuid4()),
                        portfolio_id=portfolio.id,
                        entry_type=entry_type,
                        amount=signed_amount,
                        currency=portfolio.currency,
                        description=request.description,
                        idempotency_key=request.idempotency_key,
                    )
                )
                session.flush()
        except IntegrityError as exc:
            # A concurrent request may have claimed the same idempotency key.
            raise IdempotencyConflictError from exc
        return self.get()

    def _validate_ledger_invariants(
        self, session: Session, portfolio: PortfolioModel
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
            raise PortfolioLedgerInvariantError(
                "El asiento inicial no coincide con la cartera."
            )

        running_balance = Decimal("0")
        for entry in entries:
            if not self._valid_ledger_entry(entry, portfolio):
                raise PortfolioLedgerInvariantError(
                    "El libro contiene un asiento de tipo, signo, moneda o referencias inválidas."
                )
            running_balance += entry.amount
            if running_balance < 0:
                raise PortfolioLedgerInvariantError(
                    "El libro registra saldo negativo."
                )

        ledger_cash = Decimal(str(
            session.scalar(
                select(func.coalesce(func.sum(LedgerEntryModel.amount), 0)).where(
                    LedgerEntryModel.portfolio_id == portfolio.id
                )
            ) or 0
        ))
        reserved_cash = self._active_reserved_cash(session, portfolio)
        if running_balance != ledger_cash or reserved_cash < 0 or reserved_cash > ledger_cash:
            raise PortfolioLedgerInvariantError(
                "El saldo contable y las reservas activas no concuerdan."
            )

    @staticmethod
    def _valid_ledger_entry(entry: LedgerEntryModel, portfolio: PortfolioModel) -> bool:
        if entry.currency != portfolio.currency:
            return False
        if entry.entry_type in {"INITIAL_DEPOSIT", "DEPOSIT"}:
            return entry.amount > 0 and entry.order_id is None and entry.fill_id is None
        if entry.entry_type == "WITHDRAWAL":
            return entry.amount < 0 and entry.order_id is None and entry.fill_id is None
        if entry.entry_type == "PAPER_BUY_SETTLEMENT":
            return (
                portfolio.currency == "USDT"
                and entry.currency == "USDT"
                and entry.amount < 0
                and entry.order_id is not None
                and entry.fill_id is not None
            )
        return False

    def _active_reserved_cash(
        self, session: Session, portfolio: PortfolioModel
    ) -> Decimal:
        rows = session.execute(
            select(PaperCashReservationModel, PaperOrderModel, PaperCostPolicyModel, PaperTradingRuleModel)
            .join(
                PaperOrderModel,
                PaperOrderModel.id == PaperCashReservationModel.order_id,
            )
            .outerjoin(
                PaperCostPolicyModel,
                PaperCostPolicyModel.id == PaperCashReservationModel.cost_policy_id,
            )
            .outerjoin(
                PaperTradingRuleModel,
                PaperTradingRuleModel.id == PaperCashReservationModel.trading_rule_id,
            )
            .where(
                PaperCashReservationModel.portfolio_id == portfolio.id,
                PaperCashReservationModel.status == "ACTIVE",
            )
        ).all()

        reserved_cash = Decimal("0")
        for reservation, order, policy, trading_rule in rows:
            lifecycle = session.scalar(
                select(PaperOrderLifecycleModel).where(
                    PaperOrderLifecycleModel.order_id == order.id
                )
            )
            if (
                reservation.currency != portfolio.currency
                or order.portfolio_id != portfolio.id
                or order.side != "LONG"
                or order.order_type != "LIMIT"
                or lifecycle is None
                or lifecycle.status != "AWAITING_PRICE"
                or policy is None
                or policy.version != reservation.cost_policy_version
                or policy.symbol != order.symbol
                or policy.quote_currency != reservation.currency
                or policy.status not in {"APPROVED", "RETIRED"}
                or reservation.notional is None
                or reservation.fee_allowance is None
                or reservation.slippage_allowance is None
                or reservation.amount != reservation.notional + reservation.fee_allowance + reservation.slippage_allowance
                or trading_rule is None
                or trading_rule.version != reservation.trading_rule_version
                or trading_rule.symbol != order.symbol
                or trading_rule.quote_currency != reservation.currency
                or trading_rule.status not in {"APPROVED", "RETIRED"}
                or reservation.tick_size is None
                or reservation.step_size is None
                or reservation.min_quantity is None
                or reservation.max_quantity is None
                or reservation.min_notional is None
                or reservation.tick_size != trading_rule.tick_size
                or reservation.step_size != trading_rule.step_size
                or reservation.min_quantity != trading_rule.min_quantity
                or reservation.max_quantity != trading_rule.max_quantity
                or reservation.min_notional != trading_rule.min_notional
            ):
                raise PortfolioReservationInvariantError(
                    "Existe una reserva activa incompatible con la cartera o su orden; "
                    "se bloquea el cálculo de efectivo disponible."
                )
            reservation_state = session.scalar(
                select(PaperCashReservationStateModel).where(
                    PaperCashReservationStateModel.reservation_id == reservation.id
                )
            )
            movements = session.scalars(
                select(PaperCashReservationMovementModel)
                .where(PaperCashReservationMovementModel.reservation_id == reservation.id)
                .order_by(PaperCashReservationMovementModel.movement_sequence)
            ).all()
            if (
                lifecycle is None
                or lifecycle.status != "AWAITING_PRICE"
                or reservation_state is None
                or reservation_state.status != "ACTIVE"
                or not movements
                or movements[0].movement_type != "RESERVED"
                or movements[0].movement_sequence != 1
                or movements[0].amount != reservation.amount
                or movements[0].currency != reservation.currency
            ):
                raise PortfolioReservationInvariantError(
                    "La proyección o el movimiento inicial de una reserva activa no concuerda."
                )
            if any(
                movement.movement_sequence != index
                or movement.currency != reservation.currency
                or movement.amount <= 0
                for index, movement in enumerate(movements, start=1)
            ):
                raise PortfolioReservationInvariantError(
                    "La secuencia o moneda de movimientos de reserva es inválida."
                )
            consumed = sum(
                (movement.amount for movement in movements if movement.movement_type == "CONSUMED"),
                Decimal("0"),
            )
            released = sum(
                (movement.amount for movement in movements if movement.movement_type == "RELEASED"),
                Decimal("0"),
            )
            if any(
                movement.movement_type not in {"RESERVED", "CONSUMED", "RELEASED"}
                for movement in movements
            ):
                raise PortfolioReservationInvariantError(
                    "Una reserva activa contiene un movimiento de cierre legacy inesperado."
                )
            expected_remaining = reservation.amount - consumed - released
            if (
                expected_remaining <= 0
                or reservation_state.remaining_amount != expected_remaining
                or reservation_state.status != "ACTIVE"
                or consumed + released >= reservation.amount
            ):
                raise PortfolioReservationInvariantError(
                    "El remanente proyectado no concuerda con los movimientos append-only."
                )
            reserved_cash += expected_remaining
        return reserved_cash

    def _response_from_session(
        self, session: Session, portfolio: PortfolioModel
    ) -> PortfolioResponse:
        entries = session.scalars(
            select(LedgerEntryModel)
            .where(LedgerEntryModel.portfolio_id == portfolio.id)
            .order_by(LedgerEntryModel.created_at, LedgerEntryModel.id)
        ).all()
        return self._build_response(session, portfolio, entries)

    def get(self) -> PortfolioResponse:
        with self._session_factory() as session:
            portfolio = session.scalar(
                select(PortfolioModel)
                .options(selectinload(PortfolioModel.ledger))
                .where(PortfolioModel.singleton_key == 1)
                .with_for_update()
            )
            if portfolio is None:
                raise PortfolioNotFoundError
            entries = sorted(
                portfolio.ledger, key=lambda item: (item.created_at, item.id)
            )
            return self._build_response(session, portfolio, entries)

    def _build_response(
        self,
        session: Session,
        portfolio: PortfolioModel,
        entries: list[LedgerEntryModel],
    ) -> PortfolioResponse:
        ledger = tuple(
            LedgerEntry(
                id=UUID(entry.id),
                entry_type=entry.entry_type,
                amount=entry.amount,
                currency=entry.currency,
                description=entry.description,
                created_at=entry.created_at,
            )
            for entry in entries
        )
        ledger_balance = sum((entry.amount for entry in ledger), Decimal("0"))
        reserved_cash = self._active_reserved_cash(session, portfolio)
        return PortfolioResponse(
            id=UUID(portfolio.id),
            currency=portfolio.currency,
            initial_balance=portfolio.initial_balance,
            ledger_balance=ledger_balance,
            reserved_cash=reserved_cash,
            available_balance=ledger_balance - reserved_cash,
            ledger=ledger,
            persistence=(
                "POSTGRESQL"
                if session.get_bind().dialect.name == "postgresql"
                else "SQLITE_LOCAL"
            ),
        )

    def reconcile(self) -> ReconciliationResponse:
        """Check ledger and active-reservation invariants without changing data."""
        with self._session_factory() as session:
            portfolio = session.scalar(
                select(PortfolioModel)
                .where(PortfolioModel.singleton_key == 1)
                .with_for_update()
            )
            if portfolio is None:
                raise PortfolioNotFoundError
            entries = session.scalars(
                select(LedgerEntryModel)
                .where(LedgerEntryModel.portfolio_id == portfolio.id)
                .order_by(LedgerEntryModel.created_at, LedgerEntryModel.id)
            ).all()

            issues: list[ReconciliationIssue] = []
            initial_entries = [
                entry for entry in entries if entry.entry_type == "INITIAL_DEPOSIT"
            ]
            if len(initial_entries) != 1:
                issues.append(
                    ReconciliationIssue(
                        code="INITIAL_DEPOSIT_COUNT",
                        description="Debe existir exactamente un asiento de capital inicial.",
                    )
                )
            elif initial_entries[0].amount != portfolio.initial_balance:
                issues.append(
                    ReconciliationIssue(
                        code="INITIAL_BALANCE_MISMATCH",
                        description="El asiento inicial no coincide con el capital inicial configurado.",
                    )
                )

            running_balance = Decimal("0")
            for entry in entries:
                if entry.currency != portfolio.currency:
                    issues.append(
                        ReconciliationIssue(
                            code="CURRENCY_MISMATCH",
                            description=f"El movimiento {entry.id} tiene una moneda distinta a la cartera.",
                        )
                    )
                if not self._valid_ledger_entry(entry, portfolio):
                    issues.append(
                        ReconciliationIssue(
                            code="INVALID_ENTRY",
                            description=f"El movimiento {entry.id} tiene tipo o signo inválido.",
                        )
                    )
                running_balance += entry.amount
                if running_balance < 0:
                    issues.append(
                        ReconciliationIssue(
                            code="NEGATIVE_RUNNING_BALANCE",
                            description=f"El libro registra saldo negativo tras el movimiento {entry.id}.",
                        )
                    )

            reservation_rows = session.execute(
                select(
                    PaperCashReservationModel,
                    PaperOrderModel,
                    PaperCostPolicyModel,
                    PaperTradingRuleModel,
                )
                .join(
                    PaperOrderModel,
                    PaperOrderModel.id == PaperCashReservationModel.order_id,
                )
                .outerjoin(
                    PaperCostPolicyModel,
                    PaperCostPolicyModel.id == PaperCashReservationModel.cost_policy_id,
                )
                .outerjoin(
                    PaperTradingRuleModel,
                    PaperTradingRuleModel.id == PaperCashReservationModel.trading_rule_id,
                )
                .where(
                    PaperCashReservationModel.portfolio_id == portfolio.id,
                    PaperCashReservationModel.status == "ACTIVE",
                )
            ).all()
            try:
                active_reserved_cash = self._active_reserved_cash(session, portfolio)
            except PortfolioReservationInvariantError:
                # On any projection/movement inconsistency, retain the full original
                # reservation as a conservative hold; never overstate available cash.
                active_reserved_cash = sum(
                    (reservation.amount for reservation, *_ in reservation_rows),
                    Decimal("0"),
                )
                issues.append(
                    ReconciliationIssue(
                        code="RESERVATION_MOVEMENT_MISMATCH",
                        description="Las proyecciones o movimientos append-only no concuerdan; se conserva el importe original como reserva conservadora.",
                    )
                )
            for reservation, order, policy, trading_rule in reservation_rows:
                if reservation.currency != portfolio.currency:
                    issues.append(
                        ReconciliationIssue(
                            code="RESERVATION_CURRENCY_MISMATCH",
                            description=f"La reserva {reservation.id} usa una moneda distinta a la cartera.",
                        )
                    )
                lifecycle = session.scalar(
                    select(PaperOrderLifecycleModel).where(
                        PaperOrderLifecycleModel.order_id == order.id
                    )
                )
                if (
                    order.portfolio_id != portfolio.id
                    or order.side != "LONG"
                    or order.order_type != "LIMIT"
                    or lifecycle is None
                    or lifecycle.status != "AWAITING_PRICE"
                ):
                    issues.append(
                        ReconciliationIssue(
                            code="INVALID_ACTIVE_RESERVATION",
                            description=f"La reserva {reservation.id} no corresponde a una orden LIMIT LONG pendiente de la cartera.",
                        )
                    )
                if (
                    policy is None
                    or policy.version != reservation.cost_policy_version
                    or policy.symbol != order.symbol
                    or policy.quote_currency != reservation.currency
                    or policy.status not in {"APPROVED", "RETIRED"}
                    or reservation.notional is None
                    or reservation.fee_allowance is None
                    or reservation.slippage_allowance is None
                    or reservation.amount != reservation.notional + reservation.fee_allowance + reservation.slippage_allowance
                ):
                    issues.append(
                        ReconciliationIssue(
                            code="RESERVATION_POLICY_MISMATCH",
                            description=f"La reserva {reservation.id} no conserva una referencia coherente a su política de costes.",
                        )
                    )
                if (
                    trading_rule is None
                    or trading_rule.version != reservation.trading_rule_version
                    or trading_rule.symbol != order.symbol
                    or trading_rule.quote_currency != reservation.currency
                    or trading_rule.status not in {"APPROVED", "RETIRED"}
                    or reservation.tick_size is None
                    or reservation.step_size is None
                    or reservation.min_quantity is None
                    or reservation.max_quantity is None
                    or reservation.min_notional is None
                    or reservation.tick_size != trading_rule.tick_size
                    or reservation.step_size != trading_rule.step_size
                    or reservation.min_quantity != trading_rule.min_quantity
                    or reservation.max_quantity != trading_rule.max_quantity
                    or reservation.min_notional != trading_rule.min_notional
                ):
                    issues.append(
                        ReconciliationIssue(
                            code="RESERVATION_MARKET_RULE_MISMATCH",
                            description=f"La reserva {reservation.id} no conserva una referencia coherente a su regla de mercado.",
                        )
                    )

            available_cash = running_balance - active_reserved_cash
            if active_reserved_cash > running_balance:
                issues.append(
                    ReconciliationIssue(
                        code="RESERVATIONS_EXCEED_LEDGER_CASH",
                        description="Las reservas activas superan el efectivo contable disponible.",
                    )
                )

            return ReconciliationResponse(
                status="INCONSISTENT" if issues else "CONSISTENT",
                portfolio_id=portfolio.id,
                currency=portfolio.currency,
                ledger_entries=len(entries),
                initial_balance=portfolio.initial_balance,
                calculated_balance=running_balance,
                active_reserved_cash=active_reserved_cash,
                available_cash=available_cash,
                issues=tuple(issues),
            )

    def reset_for_tests(self) -> None:
        """Clear isolated test data without weakening production append-only guarantees."""
        from app.db.base import Base

        bind = self._session_factory.kw.get("bind")
        if bind is None:
            raise RuntimeError("La fábrica de sesiones de pruebas necesita un bind explícito.")
        Base.metadata.create_all(bind=bind)

        with self._session_factory.begin() as session:
            if bind.dialect.name == "postgresql":
                # TRUNCATE bypasses row-level append-only triggers and is safe here
                # because this helper is restricted to isolated test databases.
                names = [
                    bind.dialect.identifier_preparer.quote(table.name)
                    for table in Base.metadata.sorted_tables
                ]
                if names:
                    session.execute(text(
                        f"TRUNCATE TABLE {', '.join(names)} RESTART IDENTITY CASCADE"
                    ))
                return

            sqlite_triggers = (
                ("trg_paper_cash_reservation_movements_immutable_update",
                 "trg_paper_cash_reservation_movements_immutable_delete"),
                ("trg_paper_execution_events_immutable_update",
                 "trg_paper_execution_events_immutable_delete"),
                ("trg_paper_fills_immutable_update",
                 "trg_paper_fills_immutable_delete"),
            )
            if bind.dialect.name == "sqlite":
                for pair in sqlite_triggers:
                    for trigger_name in pair:
                        session.execute(text(f"DROP TRIGGER IF EXISTS {trigger_name}"))

            session.query(PaperOrderEvaluationModel).delete()
            session.query(PaperCashReservationMovementModel).delete()
            session.query(PaperFillModel).delete()
            session.query(PaperCashReservationStateModel).delete()
            session.query(PaperOrderLifecycleModel).delete()
            session.query(PaperExecutionEventModel).delete()
            session.query(PaperCashReservationModel).delete()
            session.query(PaperOrderEventModel).delete()
            session.query(PaperOrderModel).delete()
            session.query(PositionAuditModel).delete()
            session.query(PaperPositionModel).delete()
            session.query(LedgerEntryModel).delete()
            session.query(PortfolioModel).delete()

            if bind.dialect.name == "sqlite":
                for table in (
                    "paper_cash_reservation_movements",
                    "paper_execution_events",
                    "paper_fills",
                ):
                    session.execute(text(f"""
                        CREATE TRIGGER trg_{table}_immutable_update
                        BEFORE UPDATE ON {table}
                        BEGIN SELECT RAISE(ABORT, 'paper execution records are immutable'); END
                    """))
                    session.execute(text(f"""
                        CREATE TRIGGER trg_{table}_immutable_delete
                        BEFORE DELETE ON {table}
                        BEGIN SELECT RAISE(ABORT, 'paper execution records are immutable'); END
                    """))
