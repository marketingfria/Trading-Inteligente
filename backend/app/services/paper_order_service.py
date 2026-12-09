from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import PaperCashReservationModel, PaperOrderEventModel, PaperOrderModel, PortfolioModel
from app.schemas.orders import CancelPaperOrderRequest, PaperOrderResponse
from trading_engine.domain_contracts import CreatePaperOrder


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
                    decision = (
                        "ALREADY_CREATED" if existing.status == "AWAITING_PRICE"
                        else "ALREADY_CANCELLED"
                    )
                    return self._response(existing, decision)
                if prior_event is not None:
                    raise PaperOrderIdempotencyConflictError

                order = PaperOrderModel(
                    id=str(uuid4()), portfolio_id=portfolio.id,
                    symbol=request.symbol, side=request.side,
                    order_type=request.order_type, quantity=request.quantity,
                    limit_price=request.limit_price, stop_price=request.stop_price,
                    status="AWAITING_PRICE", idempotency_key=request.idempotency_key,
                    created_at=datetime.now(timezone.utc),
                )
                session.add(order)
                session.flush()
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
                return self._response(order, "CREATED")
        except IntegrityError as exc:
            raise PaperOrderIdempotencyConflictError from exc

    def cancel(
        self, order_id: UUID, request: CancelPaperOrderRequest
    ) -> PaperOrderResponse:
        with self._session_factory.begin() as session:
            portfolio = self._locked_portfolio(session)
            order = session.scalar(select(PaperOrderModel).where(
                PaperOrderModel.id == str(order_id),
                PaperOrderModel.portfolio_id == portfolio.id,
            ).with_for_update())
            if order is None:
                raise PaperOrderNotFoundError
            prior_event = session.scalar(select(PaperOrderEventModel).where(
                PaperOrderEventModel.idempotency_key == request.idempotency_key
            ))
            if prior_event is not None:
                if prior_event.action != "CANCELLED" or prior_event.order_id != order.id:
                    raise PaperOrderIdempotencyConflictError
                return self._response(order, "ALREADY_CANCELLED")
            if order.status != "AWAITING_PRICE":
                raise PaperOrderAlreadyCancelledError

            # Lock order -> reservation after the portfolio root lock.
            reservation = session.scalar(
                select(PaperCashReservationModel)
                .where(PaperCashReservationModel.order_id == order.id)
                .with_for_update()
            )
            reservation_release = None
            now = datetime.now(timezone.utc)
            if reservation is not None:
                if reservation.status != "ACTIVE":
                    raise PaperOrderReservationInvariantError(
                        "La orden pendiente tiene una reserva que no está ACTIVE."
                    )
                reservation.status = "RELEASED"
                reservation.resolved_at = now
                reservation_release = {
                    "reservation_id": reservation.id,
                    "released_amount": str(reservation.amount),
                    "currency": reservation.currency,
                }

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
            return self._response(order, "CANCELLED")

    @staticmethod
    def _request_payload(request: CreatePaperOrder) -> dict:
        """Keep the persisted idempotency snapshot byte-for-byte compatible in shape."""
        return {
            "symbol": request.symbol,
            "side": request.side,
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
    def _response(order: PaperOrderModel, decision: str) -> PaperOrderResponse:
        return PaperOrderResponse(
            order_id=UUID(order.id), symbol=order.symbol, side=order.side,
            order_type=order.order_type, quantity=order.quantity,
            limit_price=order.limit_price, stop_price=order.stop_price,
            status=order.status, risk_decision="NOT_EVALUATED",
            created_at=order.created_at, cancelled_at=order.cancelled_at,
            decision=decision,
        )

