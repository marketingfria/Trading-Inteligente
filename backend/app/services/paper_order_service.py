from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import (
    PaperCashReservationModel,
    PaperCashReservationMovementModel,
    PaperCashReservationStateModel,
    PaperExecutionEventModel,
    PaperOrderEventModel,
    PaperOrderLifecycleModel,
    PaperOrderModel,
    PortfolioModel,
)
from app.schemas.orders import PaperOrderResponse
from trading_engine.domain_contracts import CancelPaperOrder, CreatePaperOrder


class PortfolioMissingForOrderError(Exception):
    pass


class PaperOrderNotFoundError(Exception):
    pass


class PaperOrderAlreadyCancelledError(Exception):
    pass


class PaperOrderIdempotencyConflictError(Exception):
    pass


class PaperOrderReservationInvariantError(Exception):
    pass


class PaperOrderService:
    """Manage paper intents and atomically release cash reservations on cancellation."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        if session_factory is None:
            raise ValueError("Se requiere una fábrica de sesiones para las órdenes PAPER.")
        self._session_factory = session_factory

    def create(self, request: CreatePaperOrder) -> PaperOrderResponse:
        if request.trade_action != "BUY" or request.side != "LONG":
            raise ValueError("En esta fase Spot solo se admiten órdenes BUY + LONG; SELL y SHORT están bloqueadas.")
        try:
            with self._session_factory.begin() as session:
                portfolio = self._locked_portfolio(session)
                prior_event = session.scalar(select(PaperOrderEventModel).where(
                    PaperOrderEventModel.idempotency_key == request.idempotency_key
                ))
                existing = session.scalar(select(PaperOrderModel).where(
                    PaperOrderModel.idempotency_key == request.idempotency_key
                ))
                if existing is not None:
                    if (
                        prior_event is None or prior_event.action != "CREATED"
                        or prior_event.payload.get("request") != self._request_payload(request)
                    ):
                        raise PaperOrderIdempotencyConflictError
                    lifecycle = self._load_lifecycle(session, existing.id, lock=True)
                    if lifecycle is None:
                        raise PaperOrderReservationInvariantError(
                            "La orden existente no tiene una proyección de ciclo de vida."
                        )
                    decision = (
                        "ALREADY_CANCELLED" if lifecycle.status == "CANCELLED"
                        else "ALREADY_CREATED"
                    )
                    return self._response(existing, lifecycle, decision)
                if prior_event is not None:
                    raise PaperOrderIdempotencyConflictError

                order = PaperOrderModel(
                    id=str(uuid4()), portfolio_id=portfolio.id,
                    symbol=request.symbol, side=request.side,
                    trade_action=request.trade_action,
                    order_type=request.order_type, quantity=request.quantity,
                    limit_price=request.limit_price, stop_price=request.stop_price,
                    status="AWAITING_PRICE", idempotency_key=request.idempotency_key,
                    created_at=datetime.now(timezone.utc),
                )
                session.add(order)
                session.flush()
                lifecycle = PaperOrderLifecycleModel(
                    id=str(uuid4()), order_id=order.id,
                    status="AWAITING_PRICE", version=1, updated_at=order.created_at,
                )
                session.add(lifecycle)
                session.add(PaperOrderEventModel(
                    id=str(uuid4()), order_id=order.id, action="CREATED",
                    idempotency_key=request.idempotency_key,
                    payload={
                        "request": self._request_payload(request),
                        "risk_decision": "NOT_EVALUATED",
                        "reserved_exposure": "0",
                    },
                    created_at=order.created_at,
                ))
                session.flush()
                return self._response(order, lifecycle, "CREATED")
        except IntegrityError as exc:
            raise PaperOrderIdempotencyConflictError from exc

    def cancel(
        self, order_id: UUID, request: CancelPaperOrder
    ) -> PaperOrderResponse:
        with self._session_factory.begin() as session:
            portfolio = self._locked_portfolio(session)
            order = session.scalar(select(PaperOrderModel).where(
                PaperOrderModel.id == str(order_id),
                PaperOrderModel.portfolio_id == portfolio.id,
            ).with_for_update())
            if order is None:
                raise PaperOrderNotFoundError
            lifecycle = self._load_lifecycle(session, order.id, lock=True)
            if lifecycle is None:
                raise PaperOrderReservationInvariantError(
                    "La orden no tiene una proyección de ciclo de vida."
                )
            prior_event = session.scalar(select(PaperOrderEventModel).where(
                PaperOrderEventModel.idempotency_key == request.idempotency_key
            ))
            if prior_event is not None:
                if prior_event.action != "CANCELLED" or prior_event.order_id != order.id:
                    raise PaperOrderIdempotencyConflictError
                return self._response(order, lifecycle, "ALREADY_CANCELLED")
            if lifecycle.status != "AWAITING_PRICE":
                raise PaperOrderAlreadyCancelledError

            # Lock order -> reservation -> reservation projection after portfolio.
            reservation = session.scalar(
                select(PaperCashReservationModel)
                .where(PaperCashReservationModel.order_id == order.id)
                .with_for_update()
            )
            reservation_release = None
            now = datetime.now(timezone.utc)
            execution_event = PaperExecutionEventModel(
                id=str(uuid4()), order_id=order.id, event_type="CANCELLED",
                from_status="AWAITING_PRICE", to_status="CANCELLED",
                idempotency_key=f"cancel:{uuid4()}",
                payload={"reason": "USER_CANCELLED", "source": "paper_order_service"},
                created_at=now,
            )
            session.add(execution_event)
            session.flush()

            if reservation is not None:
                if reservation.status != "ACTIVE":
                    raise PaperOrderReservationInvariantError(
                        "La orden pendiente tiene una reserva que no está ACTIVE."
                    )
                reservation_state = session.scalar(
                    select(PaperCashReservationStateModel)
                    .where(PaperCashReservationStateModel.reservation_id == reservation.id)
                    .with_for_update()
                )
                if (
                    reservation_state is None
                    or reservation_state.status != "ACTIVE"
                    or reservation_state.remaining_amount <= 0
                    or reservation_state.remaining_amount != reservation.amount
                ):
                    raise PaperOrderReservationInvariantError(
                        "La proyección de reserva no concuerda con la reserva activa."
                    )
                movements = session.scalars(
                    select(PaperCashReservationMovementModel)
                    .where(PaperCashReservationMovementModel.reservation_id == reservation.id)
                    .order_by(PaperCashReservationMovementModel.movement_sequence)
                    .with_for_update()
                ).all()
                if (
                    len(movements) != 1
                    or movements[0].movement_type != "RESERVED"
                    or movements[0].amount != reservation.amount
                    or movements[0].currency != reservation.currency
                ):
                    raise PaperOrderReservationInvariantError(
                        "Los movimientos no concuerdan con la reserva inicial; se bloquea la cancelación."
                    )

                release_amount = reservation_state.remaining_amount
                reservation.status = "RELEASED"
                reservation.resolved_at = now
                reservation_state.status = "RESOLVED"
                reservation_state.remaining_amount = 0
                reservation_state.version += 1
                reservation_state.updated_at = now
                session.add(PaperCashReservationMovementModel(
                    id=str(uuid4()), reservation_id=reservation.id, order_id=order.id,
                    movement_sequence=2, movement_type="RELEASED",
                    amount=release_amount,
                    currency=reservation.currency, fill_id=None,
                    execution_event_id=execution_event.id,
                    idempotency_key=f"release:{uuid4()}",
                    reason="Liberación íntegra por cancelación de orden PAPER no ejecutada.",
                    created_at=now,
                ))
                reservation_release = {
                    "reservation_id": reservation.id,
                    "released_amount": str(reservation.amount),
                    "currency": reservation.currency,
                }

            lifecycle.status = "CANCELLED"
            lifecycle.version += 1
            lifecycle.updated_at = now
            order.status = "CANCELLED"
            order.cancelled_at = now
            session.add(PaperOrderEventModel(
                id=str(uuid4()), order_id=order.id, action="CANCELLED",
                idempotency_key=request.idempotency_key,
                payload={
                    "cancelled_at": now.isoformat(),
                    "cash_reservation_release": reservation_release,
                },
                created_at=now,
            ))
            session.flush()
            return self._response(order, lifecycle, "CANCELLED")

    @staticmethod
    def _request_payload(request: CreatePaperOrder) -> dict:
        """Keep the persisted idempotency snapshot byte-for-byte compatible in shape."""
        return {
            "symbol": request.symbol,
            "side": request.side,
            "trade_action": request.trade_action,
            "order_type": request.order_type,
            "quantity": str(request.quantity),
            "stop_price": str(request.stop_price),
            "limit_price": str(request.limit_price) if request.limit_price is not None else None,
            "idempotency_key": request.idempotency_key,
        }

    def _locked_portfolio(self, session: Session) -> PortfolioModel:
        portfolio = session.scalar(select(PortfolioModel).where(
            PortfolioModel.singleton_key == 1
        ).with_for_update())
        if portfolio is None:
            raise PortfolioMissingForOrderError
        return portfolio

    @staticmethod
    def _load_lifecycle(
        session: Session, order_id: str, *, lock: bool = False
    ) -> PaperOrderLifecycleModel | None:
        statement = select(PaperOrderLifecycleModel).where(
            PaperOrderLifecycleModel.order_id == order_id
        )
        if lock:
            statement = statement.with_for_update()
        return session.scalar(statement)

    @staticmethod
    def _response(
        order: PaperOrderModel,
        lifecycle: PaperOrderLifecycleModel,
        decision: str,
    ) -> PaperOrderResponse:
        return PaperOrderResponse(
            order_id=UUID(order.id), symbol=order.symbol, side=order.side,
            trade_action=order.trade_action,
            order_type=order.order_type, quantity=order.quantity,
            limit_price=order.limit_price, stop_price=order.stop_price,
            status=lifecycle.status, risk_decision="NOT_EVALUATED",
            created_at=order.created_at, cancelled_at=order.cancelled_at,
            decision=decision,
        )

