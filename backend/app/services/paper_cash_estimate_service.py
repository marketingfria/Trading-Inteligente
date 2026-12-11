"""Read-only cash reservation estimator for approved paper cost policies.

This service never creates reservations, ledger entries, fills, or positions.
"""
from dataclasses import dataclass
from decimal import Decimal, ROUND_UP
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import (
    PaperCostPolicyModel,
    PaperOrderLifecycleModel,
    PaperOrderModel,
    PortfolioModel,
)


CASH_QUANTUM = Decimal("0.00000001")


class CostEstimateOrderNotFoundError(Exception):
    pass


class CostEstimatePortfolioMissingError(Exception):
    pass


class UnsupportedCashEstimateOrderError(Exception):
    pass


class CostPolicyNotApprovedError(Exception):
    pass


class AmbiguousApprovedCostPolicyError(Exception):
    pass


@dataclass(frozen=True)
class PaperCashEstimate:
    order_id: UUID
    symbol: str
    quote_currency: str
    policy_id: UUID
    policy_version: int
    quantity: Decimal
    limit_price: Decimal
    notional: Decimal
    fee_rate: Decimal
    fee_allowance: Decimal
    slippage_buffer_rate: Decimal
    slippage_allowance: Decimal
    required_cash: Decimal


class PaperCashEstimateService:
    """Derive a conservative estimate from a persisted order and one approved policy."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        if session_factory is None:
            raise ValueError("Se requiere una fábrica de sesiones para estimar efectivo PAPER.")
        self._session_factory = session_factory

    def estimate_for_order(self, order_id: UUID) -> PaperCashEstimate:
        with self._session_factory() as session:
            portfolio = session.scalar(
                select(PortfolioModel).where(PortfolioModel.singleton_key == 1)
            )
            if portfolio is None:
                raise CostEstimatePortfolioMissingError
            order = session.scalar(
                select(PaperOrderModel).where(
                    PaperOrderModel.id == str(order_id),
                    PaperOrderModel.portfolio_id == portfolio.id,
                )
            )
            if order is None:
                raise CostEstimateOrderNotFoundError
            return self.estimate_in_session(session, order_id, portfolio=portfolio, order=order)

    def estimate_in_session(
        self,
        session: Session,
        order_id: UUID,
        *,
        portfolio: PortfolioModel,
        order: PaperOrderModel,
    ) -> PaperCashEstimate:
        """Calculate inside a caller-owned transaction and reuse its row locks."""
        if order.id != str(order_id) or order.portfolio_id != portfolio.id:
            raise CostEstimateOrderNotFoundError
        lifecycle = session.scalar(
            select(PaperOrderLifecycleModel).where(
                PaperOrderLifecycleModel.order_id == order.id
            )
        )
        if (
            lifecycle is None
            or lifecycle.status != "AWAITING_PRICE"
            or order.side != "LONG"
            or order.trade_action != "BUY"
            or order.order_type != "LIMIT"
            or order.limit_price is None
            or portfolio.currency != "USDT"
            or not order.symbol.endswith("USDT")
        ):
            raise UnsupportedCashEstimateOrderError(
                "Solo se estiman órdenes BUY LIMIT LONG pendientes, Spot y cotizadas en USDT."
            )

        policies = session.scalars(
            select(PaperCostPolicyModel)
            .where(
                PaperCostPolicyModel.symbol == order.symbol,
                PaperCostPolicyModel.quote_currency == portfolio.currency,
                PaperCostPolicyModel.status == "APPROVED",
            )
            .with_for_update()
        ).all()

        if not policies:
            raise CostPolicyNotApprovedError(
                f"No existe una política de costes aprobada para {order.symbol}."
            )
        if len(policies) != 1:
            raise AmbiguousApprovedCostPolicyError(
                f"Hay {len(policies)} políticas aprobadas para {order.symbol}; "
                "se requiere exactamente una."
            )

        policy = policies[0]
        notional = self._round_up(order.quantity * order.limit_price)
        fee_allowance = self._round_up(notional * policy.fee_rate)
        slippage_allowance = self._round_up(
            notional * policy.slippage_buffer_rate
        )
        required_cash = self._round_up(
            notional + fee_allowance + slippage_allowance
        )

        return PaperCashEstimate(
            order_id=UUID(order.id),
            symbol=order.symbol,
            quote_currency=portfolio.currency,
            policy_id=UUID(policy.id),
            policy_version=policy.version,
            quantity=order.quantity,
            limit_price=order.limit_price,
            notional=notional,
            fee_rate=policy.fee_rate,
            fee_allowance=fee_allowance,
            slippage_buffer_rate=policy.slippage_buffer_rate,
            slippage_allowance=slippage_allowance,
            required_cash=required_cash,
        )

    @staticmethod
    def _round_up(value: Decimal) -> Decimal:
        return value.quantize(CASH_QUANTUM, rounding=ROUND_UP)

