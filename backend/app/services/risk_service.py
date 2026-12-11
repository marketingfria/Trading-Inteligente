from decimal import Decimal, ROUND_DOWN, ROUND_UP
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import LedgerEntryModel, PaperPositionModel, PortfolioModel, RiskAssessmentModel
from app.schemas.risk import RiskAssessmentHistoryResponse, RiskAssessmentSummary, RiskCheckResponse
from trading_engine.domain_contracts import RiskCheck

RISK_LIMIT_PERCENT = Decimal("1.00")
MAX_EXPOSURE_PERCENT = Decimal("10.00")
HUNDRED = Decimal("100")
BASIS_POINTS = Decimal("10000")
QUANTITY_PRECISION = Decimal("0.00000001")
MONEY_PRECISION = Decimal("0.01")


class PortfolioMissingForRiskError(Exception):
    pass


def _floor(value: Decimal, precision: Decimal) -> Decimal:
    return value.quantize(precision, rounding=ROUND_DOWN)


def _ceil(value: Decimal, precision: Decimal) -> Decimal:
    return value.quantize(precision, rounding=ROUND_UP)


def calculate_position_size(
    request: RiskCheck, *, ledger_cash: Decimal, existing_exposure: Decimal
) -> RiskCheckResponse:
    """Pure informational calculation using equity/exposure supplied by the trusted service layer."""
    risk_per_unit = abs(request.entry_price - request.stop_price)
    cost_bps = request.round_trip_fee_bps + request.round_trip_spread_bps + request.round_trip_slippage_bps
    estimated_cost_per_unit = request.entry_price * cost_bps / BASIS_POINTS
    risk_and_cost_per_unit = risk_per_unit + estimated_cost_per_unit
    risk_budget = _floor(ledger_cash * RISK_LIMIT_PERCENT / HUNDRED, MONEY_PRECISION)
    max_notional = _floor(ledger_cash * MAX_EXPOSURE_PERCENT / HUNDRED, MONEY_PRECISION)
    remaining_exposure = max(Decimal("0"), max_notional - existing_exposure)
    quantity_by_risk = _floor(risk_budget / risk_and_cost_per_unit, QUANTITY_PRECISION)
    max_quantity_by_exposure = _floor(remaining_exposure / request.entry_price, QUANTITY_PRECISION)
    suggested_quantity = min(quantity_by_risk, max_quantity_by_exposure)
    estimated_notional = _floor(suggested_quantity * request.entry_price, MONEY_PRECISION)
    estimated_stop_loss = _ceil(suggested_quantity * risk_per_unit, MONEY_PRECISION)
    estimated_total_cost = _ceil(suggested_quantity * estimated_cost_per_unit, MONEY_PRECISION)
    estimated_total_loss = _ceil(suggested_quantity * (risk_per_unit + estimated_cost_per_unit), MONEY_PRECISION)
    return RiskCheckResponse(
        ledger_cash_used=ledger_cash,
        valuation_basis="LEDGER_CASH_ONLY",
        exposure_basis="RECORDED_POSITION_NOTIONAL",
        risk_limit_percent=RISK_LIMIT_PERCENT,
        max_risk_amount=risk_budget,
        risk_per_unit=risk_per_unit,
        estimated_cost_per_unit=estimated_cost_per_unit,
        quantity_by_risk=quantity_by_risk,
        max_position_notional=max_notional,
        existing_exposure=existing_exposure,
        remaining_exposure_capacity=remaining_exposure,
        max_quantity_by_exposure=max_quantity_by_exposure,
        suggested_quantity=suggested_quantity,
        estimated_notional=estimated_notional,
        estimated_stop_loss=estimated_stop_loss,
        estimated_total_cost=estimated_total_cost,
        estimated_total_loss=estimated_total_loss,
        message="Cálculo informativo basado solo en efectivo del ledger y nominal de posiciones registradas; no representa equity total ni autoriza órdenes.",
    )


class RiskAssessmentService:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        if session_factory is None:
            raise ValueError("session_factory es obligatorio para RiskAssessmentService.")
        self._session_factory = session_factory

    def assess(self, request: RiskCheck) -> RiskCheckResponse:
        assessment_id = uuid4()
        created_at = datetime.now(timezone.utc)
        with self._session_factory.begin() as session:
            # Lock the portfolio row so future position writers can serialize against this guard.
            portfolio = session.scalar(
                select(PortfolioModel)
                .where(PortfolioModel.singleton_key == 1)
                .with_for_update()
            )
            if portfolio is None:
                raise PortfolioMissingForRiskError

            balance = session.scalar(
                select(func.coalesce(func.sum(LedgerEntryModel.amount), 0)).where(
                    LedgerEntryModel.portfolio_id == portfolio.id
                )
            )
            ledger_cash = Decimal(str(balance or 0))
            exposure_value = session.scalar(
                select(func.coalesce(func.sum(PaperPositionModel.notional_usdt), 0)).where(
                    PaperPositionModel.portfolio_id == portfolio.id,
                    PaperPositionModel.status == "OPEN",
                )
            )
            existing_exposure = Decimal(str(exposure_value or 0))
            result = calculate_position_size(
                request, ledger_cash=ledger_cash, existing_exposure=existing_exposure
            )
            audit_request = {
                "side": request.side,
                "entry_price": str(request.entry_price),
                "stop_price": str(request.stop_price),
                "round_trip_fee_bps": str(request.round_trip_fee_bps),
                "round_trip_spread_bps": str(request.round_trip_spread_bps),
                "round_trip_slippage_bps": str(request.round_trip_slippage_bps),
                "ledger_cash_used": str(ledger_cash),
                "valuation_basis": "LEDGER_CASH_ONLY",
                "exposure_basis": "RECORDED_POSITION_NOTIONAL",
                "existing_exposure": str(existing_exposure),
            }
            session.add(RiskAssessmentModel(
                id=str(assessment_id),
                request_payload=audit_request,
                result_payload=result.model_dump(mode="json"),
                decision="INFORMATIONAL_ONLY",
                created_at=created_at,
            ))
        return result.model_copy(update={"assessment_id": assessment_id, "created_at": created_at})

    def history(self, limit: int = 50) -> RiskAssessmentHistoryResponse:
        with self._session_factory() as session:
            rows = session.scalars(
                select(RiskAssessmentModel).order_by(
                    RiskAssessmentModel.created_at.desc(), RiskAssessmentModel.id.desc()
                ).limit(limit)
            ).all()
            return RiskAssessmentHistoryResponse(assessments=tuple(
                RiskAssessmentSummary(
                    assessment_id=row.id, decision="INFORMATIONAL_ONLY",
                    side=row.request_payload["side"],
                    suggested_quantity=row.result_payload["suggested_quantity"],
                    estimated_total_loss=row.result_payload["estimated_total_loss"],
                    estimated_notional=row.result_payload["estimated_notional"],
                    created_at=row.created_at,
                ) for row in rows
            ))

