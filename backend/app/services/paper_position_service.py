from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4, UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import (
    LedgerEntryModel, PaperPositionModel, PortfolioModel, PositionAuditModel
)
from app.schemas.positions import PaperPositionResponse
from app.adapters.domain_contracts import (
    close_paper_position_to_domain, open_paper_position_to_domain,
)
from trading_engine.domain_contracts import ClosePaperPosition, OpenPaperPosition, RiskCheck
from app.services.risk_service import calculate_position_size


class PortfolioMissingForPositionError(Exception):
    pass


class PositionNotFoundError(Exception):
    pass


class PositionAlreadyClosedError(Exception):
    pass


class PositionRiskRejectedError(Exception):
    def __init__(self, suggested_quantity: Decimal):
        self.suggested_quantity = suggested_quantity


class PositionIdempotencyConflictError(Exception):
    pass


class UnsupportedPaperPositionSideError(Exception):
    """SHORT positions are not supported by the LONG Spot paper accounting model."""

    pass


class PaperPositionService:
    """Internal-only transactional guard. No HTTP endpoint or order execution."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        if session_factory is None:
            raise ValueError("Se requiere una fábrica de sesiones para gestionar posiciones PAPER.")
        self._session_factory = session_factory

    def open_position(self, request: OpenPaperPosition) -> PaperPositionResponse:
        # The approved first execution model is LONG Spot USDT only. SHORT requires
        # a separate margin/borrow/collateral/liquidation ledger and must fail closed.
        if request.side != "LONG":
            raise UnsupportedPaperPositionSideError
        try:
            with self._session_factory.begin() as session:
                portfolio = self._locked_portfolio(session)
                prior_audit = session.scalar(select(PositionAuditModel).where(
                    PositionAuditModel.idempotency_key == request.idempotency_key
                ))
                existing = session.scalar(select(PaperPositionModel).where(
                    PaperPositionModel.idempotency_key == request.idempotency_key
                ))
                if existing is not None:
                    if (
                        prior_audit is None or prior_audit.action != "OPEN"
                        or not self._same_open_request(existing, prior_audit, request)
                    ):
                        raise PositionIdempotencyConflictError
                    decision = "ALREADY_OPEN" if existing.status == "OPEN" else "ALREADY_CLOSED"
                    return self._response(existing, decision)
                if prior_audit is not None:
                    raise PositionIdempotencyConflictError

                ledger_cash_value = session.scalar(select(func.coalesce(
                    func.sum(LedgerEntryModel.amount), 0
                )).where(LedgerEntryModel.portfolio_id == portfolio.id))
                exposure_value = session.scalar(select(func.coalesce(
                    func.sum(PaperPositionModel.notional_usdt), 0
                )).where(
                    PaperPositionModel.portfolio_id == portfolio.id,
                    PaperPositionModel.status == "OPEN",
                ))
                ledger_cash = Decimal(str(ledger_cash_value or 0))
                exposure = Decimal(str(exposure_value or 0))
                risk_request = RiskCheck(
                    side=request.side, entry_price=request.entry_price,
                    stop_price=request.stop_price,
                    round_trip_fee_bps=request.round_trip_fee_bps,
                    round_trip_spread_bps=request.round_trip_spread_bps,
                    round_trip_slippage_bps=request.round_trip_slippage_bps,
                )
                risk = calculate_position_size(
                    risk_request, ledger_cash=ledger_cash, existing_exposure=exposure
                )
                if request.quantity > risk.suggested_quantity:
                    raise PositionRiskRejectedError(risk.suggested_quantity)

                position_id = str(uuid4())
                now = datetime.now(timezone.utc)
                notional = request.quantity * request.entry_price
                position = PaperPositionModel(
                    id=position_id, portfolio_id=portfolio.id, symbol=request.symbol,
                    side=request.side, quantity=request.quantity,
                    entry_price=request.entry_price, stop_price=request.stop_price,
                    notional_usdt=notional, status="OPEN",
                    idempotency_key=request.idempotency_key, opened_at=now,
                )
                session.add(position)
                session.add(PositionAuditModel(
                    id=str(uuid4()), position_id=position_id, action="OPEN",
                    idempotency_key=request.idempotency_key,
                    payload={
                        "request": self._open_request_snapshot(request),
                        "ledger_cash_used": str(ledger_cash),
                        "valuation_basis": "LEDGER_CASH_ONLY",
                        "existing_exposure": str(exposure),
                        "exposure_basis": "RECORDED_POSITION_NOTIONAL",
                        "suggested_quantity": str(risk.suggested_quantity),
                        "estimated_total_loss": str(
                            request.quantity * (risk.risk_per_unit + risk.estimated_cost_per_unit)
                        ),
                    },
                    created_at=now,
                ))
                session.flush()
                return self._response(position, "OPENED")
        except IntegrityError as exc:
            raise PositionIdempotencyConflictError from exc

    def close_position(
        self, position_id: UUID, request: ClosePaperPosition
    ) -> PaperPositionResponse:
        with self._session_factory.begin() as session:
            portfolio = self._locked_portfolio(session)
            position = session.scalar(select(PaperPositionModel).where(
                PaperPositionModel.id == str(position_id),
                PaperPositionModel.portfolio_id == portfolio.id,
            ).with_for_update())
            if position is None:
                raise PositionNotFoundError
            prior_close = session.scalar(select(PositionAuditModel).where(
                PositionAuditModel.idempotency_key == request.idempotency_key,
            ))
            if prior_close is not None:
                if prior_close.action != "CLOSE" or prior_close.position_id != position.id:
                    raise PositionIdempotencyConflictError
                return self._response(position, "ALREADY_CLOSED")
            if position.status != "OPEN":
                raise PositionAlreadyClosedError
            now = datetime.now(timezone.utc)
            position.status = "CLOSED"
            position.closed_at = now
            position.close_idempotency_key = request.idempotency_key
            session.add(PositionAuditModel(
                id=str(uuid4()), position_id=position.id, action="CLOSE",
                idempotency_key=request.idempotency_key,
                payload={"closed_at": now.isoformat()},
                created_at=now,
            ))
            session.flush()
            return self._response(position, "CLOSED")

    def _locked_portfolio(self, session: Session) -> PortfolioModel:
        portfolio = session.scalar(select(PortfolioModel).where(
            PortfolioModel.singleton_key == 1
        ).with_for_update())
        if portfolio is None:
            raise PortfolioMissingForPositionError
        return portfolio

    @staticmethod
    def _same_open_request(
        position: PaperPositionModel, audit: PositionAuditModel, request: OpenPaperPosition
    ) -> bool:
        return (
            position.symbol == request.symbol and position.side == request.side
            and position.quantity == request.quantity
            and position.entry_price == request.entry_price
            and position.stop_price == request.stop_price
            and audit.payload.get("request") == PaperPositionService._open_request_snapshot(request)
        )

    @staticmethod
    def _open_request_snapshot(request: OpenPaperPosition) -> dict:
        """Preserve the exact JSON field names and decimal strings of the former Pydantic DTO."""
        return {
            "side": request.side,
            "entry_price": str(request.entry_price),
            "stop_price": str(request.stop_price),
            "round_trip_fee_bps": str(request.round_trip_fee_bps),
            "round_trip_spread_bps": str(request.round_trip_spread_bps),
            "round_trip_slippage_bps": str(request.round_trip_slippage_bps),
            "symbol": request.symbol,
            "quantity": str(request.quantity),
            "idempotency_key": request.idempotency_key,
        }

    @staticmethod
    def _response(position: PaperPositionModel, decision: str) -> PaperPositionResponse:
        return PaperPositionResponse(
            position_id=UUID(position.id), symbol=position.symbol, side=position.side,
            quantity=position.quantity, entry_price=position.entry_price,
            stop_price=position.stop_price, notional_usdt=position.notional_usdt,
            status=position.status, opened_at=position.opened_at,
            closed_at=position.closed_at, decision=decision,
        )

