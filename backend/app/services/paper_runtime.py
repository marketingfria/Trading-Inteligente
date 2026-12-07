"""Application-scoped PAPER services sharing one persistence runtime.

This container wires services only; it does not start a trading loop, submit
exchange orders, or enable live trading.
"""
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from app.services.market_data_service import MarketDataService
from app.services.paper_cash_estimate_service import PaperCashEstimateService
from app.services.paper_cash_reservation_service import PaperCashReservationService
from app.services.paper_cost_policy_approval_service import PaperCostPolicyApprovalService
from app.services.paper_order_evaluation_service import PaperOrderEvaluationService
from app.services.paper_order_service import PaperOrderService
from app.services.paper_position_service import PaperPositionService
from app.services.paper_trading_rule_approval_service import PaperTradingRuleApprovalService
from app.services.paper_trading_rule_validator import PaperTradingRuleValidator


@dataclass(frozen=True)
class PaperServiceRuntime:
    """Services owned by one application and backed by its session factory."""

    session_factory: sessionmaker[Session]
    market_data: MarketDataService
    orders: PaperOrderService
    positions: PaperPositionService
    cash_estimates: PaperCashEstimateService
    cash_reservations: PaperCashReservationService
    cost_policies: PaperCostPolicyApprovalService
    trading_rules: PaperTradingRuleApprovalService
    order_evaluation: PaperOrderEvaluationService


def create_paper_service_runtime(
    session_factory: sessionmaker[Session],
    *,
    market_data: MarketDataService | None = None,
) -> PaperServiceRuntime:
    """Build a coherent PAPER service graph without using global SessionLocal."""
    if session_factory is None:
        raise ValueError("Se requiere una fábrica de sesiones para PAPER.")

    market_data_service = market_data or MarketDataService(session_factory=session_factory)
    cash_estimates = PaperCashEstimateService(session_factory)
    trading_rules = PaperTradingRuleApprovalService(session_factory)

    return PaperServiceRuntime(
        session_factory=session_factory,
        market_data=market_data_service,
        orders=PaperOrderService(session_factory),
        positions=PaperPositionService(session_factory),
        cash_estimates=cash_estimates,
        cash_reservations=PaperCashReservationService(
            session_factory,
            estimate_service=cash_estimates,
            trading_rule_validator=PaperTradingRuleValidator(),
        ),
        cost_policies=PaperCostPolicyApprovalService(session_factory),
        trading_rules=trading_rules,
        order_evaluation=PaperOrderEvaluationService(
            market_data=market_data_service,
            session_factory=session_factory,
        ),
    )
