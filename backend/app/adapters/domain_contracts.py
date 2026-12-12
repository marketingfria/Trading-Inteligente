"""Adapters from validated HTTP/Pydantic requests to platform-neutral contracts.

Keep this module in the backend adapter layer. The domain package must not
import this module, FastAPI, or Pydantic.
"""
from app.schemas.orders import CancelPaperOrderRequest, CreatePaperOrderRequest
from app.schemas.positions import ClosePaperPositionRequest, OpenPaperPositionRequest
from app.schemas.portfolio import CreatePortfolioRequest, LedgerMovementRequest
from app.schemas.risk import RiskCheckRequest
from trading_engine.domain_contracts import (
    CancelPaperOrder,
    CreatePaperOrder,
    CreateVirtualPortfolio,
    LedgerMovement,
    OpenPaperPosition,
    ClosePaperPosition,
    RiskCheck,
)


def cancel_paper_order_to_domain(request: CancelPaperOrderRequest) -> CancelPaperOrder:
    """Convert a validated HTTP cancellation request into a domain command."""
    return CancelPaperOrder(idempotency_key=request.idempotency_key)


def paper_order_to_domain(request: CreatePaperOrderRequest) -> CreatePaperOrder:
    """Convert an already validated API order request into a domain intent."""
    return CreatePaperOrder(
        symbol=request.symbol,
        side=request.side,
        trade_action=request.trade_action,
        order_type=request.order_type,
        quantity=request.quantity,
        stop_price=request.stop_price,
        limit_price=request.limit_price,
        idempotency_key=request.idempotency_key,
    )


def open_paper_position_to_domain(request: OpenPaperPositionRequest) -> OpenPaperPosition:
    """Convert a validated HTTP position request into a portable command."""
    return OpenPaperPosition(
        symbol=request.symbol, side=request.side, quantity=request.quantity,
        entry_price=request.entry_price, stop_price=request.stop_price,
        idempotency_key=request.idempotency_key,
        round_trip_fee_bps=request.round_trip_fee_bps,
        round_trip_spread_bps=request.round_trip_spread_bps,
        round_trip_slippage_bps=request.round_trip_slippage_bps,
    )


def close_paper_position_to_domain(request: ClosePaperPositionRequest) -> ClosePaperPosition:
    """Convert a validated HTTP close request into a portable command."""
    return ClosePaperPosition(idempotency_key=request.idempotency_key)


def risk_check_to_domain(request: RiskCheckRequest) -> RiskCheck:
    """Convert risk inputs; this remains informational, never authorization."""
    return RiskCheck(
        side=request.side,
        entry_price=request.entry_price,
        stop_price=request.stop_price,
        round_trip_fee_bps=request.round_trip_fee_bps,
        round_trip_spread_bps=request.round_trip_spread_bps,
        round_trip_slippage_bps=request.round_trip_slippage_bps,
    )


def virtual_portfolio_to_domain(
    request: CreatePortfolioRequest,
) -> CreateVirtualPortfolio:
    """Convert a validated virtual-portfolio request (USDT only)."""
    return CreateVirtualPortfolio(
        initial_balance=request.initial_balance,
        currency=request.currency,
    )


def ledger_movement_to_domain(request: LedgerMovementRequest) -> LedgerMovement:
    """Convert a validated HTTP ledger movement into a portable command."""
    return LedgerMovement(
        amount=request.amount,
        idempotency_key=request.idempotency_key,
        description=request.description,
    )
