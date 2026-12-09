from decimal import Decimal

from app.adapters.domain_contracts import (
    cancel_paper_order_to_domain,
    ledger_movement_to_domain,
    paper_order_to_domain,
    risk_check_to_domain,
    virtual_portfolio_to_domain,
)
from app.schemas.orders import CancelPaperOrderRequest, CreatePaperOrderRequest
from app.schemas.portfolio import CreatePortfolioRequest, LedgerMovementRequest
from app.schemas.risk import RiskCheckRequest
from trading_engine.domain_contracts import (
    CancelPaperOrder,
    CreatePaperOrder,
    CreateVirtualPortfolio,
    RiskCheck,
    LedgerMovement,
)


def test_paper_order_adapter_preserves_every_validated_field():
    request = CreatePaperOrderRequest(
        symbol="BTCUSDT",
        side="LONG",
        trade_action="BUY",
        order_type="LIMIT",
        quantity="0.00100000",
        stop_price="60000.00",
        limit_price="65000.00",
        idempotency_key="adapter-order-0001",
    )

    result = paper_order_to_domain(request)

    assert result == CreatePaperOrder(
        symbol="BTCUSDT",
        side="LONG",
        trade_action="BUY",
        order_type="LIMIT",
        quantity=Decimal("0.00100000"),
        stop_price=Decimal("60000.00"),
        limit_price=Decimal("65000.00"),
        idempotency_key="adapter-order-0001",
    )


def test_paper_order_adapter_preserves_market_order_without_limit_price():
    request = CreatePaperOrderRequest(
        symbol="ETHUSDT",
        side="SHORT",
        trade_action="BUY",
        order_type="MARKET",
        quantity="0.01",
        stop_price="3500",
        limit_price=None,
        idempotency_key="adapter-market-0001",
    )

    result = paper_order_to_domain(request)

    assert result.order_type == "MARKET"
    assert result.limit_price is None
    assert result.side == "SHORT"


def test_risk_adapter_preserves_all_cost_inputs_and_is_informational():
    request = RiskCheckRequest(
        side="LONG",
        entry_price="65000",
        stop_price="64000",
        round_trip_fee_bps="10.1234",
        round_trip_spread_bps="2.5000",
        round_trip_slippage_bps="3.2500",
    )

    result = risk_check_to_domain(request)

    assert result == RiskCheck(
        side="LONG",
        entry_price=Decimal("65000"),
        stop_price=Decimal("64000"),
        round_trip_fee_bps=Decimal("10.1234"),
        round_trip_spread_bps=Decimal("2.5000"),
        round_trip_slippage_bps=Decimal("3.2500"),
    )
    assert not hasattr(result, "approved_for_execution")


def test_virtual_portfolio_adapter_preserves_exact_decimal_balance():
    request = CreatePortfolioRequest(
        initial_balance="999999999.999999999",
        currency="USDT",
    )

    result = virtual_portfolio_to_domain(request)

    assert result == CreateVirtualPortfolio(
        initial_balance=Decimal("999999999.999999999"),
        currency="USDT",
    )


def test_adapters_do_not_mutate_original_pydantic_requests():
    request = CreatePaperOrderRequest(
        symbol="BTCUSDT",
        side="LONG",
        trade_action="BUY",
        order_type="LIMIT",
        quantity="0.001",
        stop_price="60000",
        limit_price="65000",
        idempotency_key="adapter-order-0002",
    )
    before = request.model_dump()

    paper_order_to_domain(request)

    assert request.model_dump() == before


def test_risk_adapter_returns_platform_neutral_contract_without_mutating_request():
    request = RiskCheckRequest(
        side="SHORT",
        entry_price="65000",
        stop_price="66000",
        round_trip_fee_bps="1.25",
        round_trip_spread_bps="2.50",
        round_trip_slippage_bps="3.75",
    )
    before = request.model_dump()

    result = risk_check_to_domain(request)

    assert isinstance(result, RiskCheck)
    assert result.side == "SHORT"
    assert result.entry_price == Decimal("65000")
    assert result.stop_price == Decimal("66000")
    assert result.round_trip_fee_bps == Decimal("1.25")
    assert result.round_trip_spread_bps == Decimal("2.50")
    assert result.round_trip_slippage_bps == Decimal("3.75")
    assert request.model_dump() == before



def test_ledger_movement_adapter_preserves_amount_key_description_and_request():
    request = LedgerMovementRequest(
        amount="125.25000000",
        idempotency_key="ledger-movement-0001",
        description="Aporte de prueba",
    )
    before = request.model_dump()

    result = ledger_movement_to_domain(request)

    assert result == LedgerMovement(
        amount=Decimal("125.25000000"),
        idempotency_key="ledger-movement-0001",
        description="Aporte de prueba",
    )
    assert request.model_dump() == before


def test_cancel_paper_order_adapter_preserves_idempotency_key_without_mutation():
    request = CancelPaperOrderRequest(idempotency_key="cancel-order-0001")
    before = request.model_dump()

    result = cancel_paper_order_to_domain(request)

    assert result == CancelPaperOrder(idempotency_key="cancel-order-0001")
    assert request.model_dump() == before
