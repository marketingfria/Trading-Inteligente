from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.orders import CreatePaperOrderRequest
from app.schemas.portfolio import CreatePortfolioRequest
from app.schemas.risk import RiskCheckRequest
from trading_engine.domain_contracts import (
    CreatePaperOrder,
    CreateVirtualPortfolio,
    RiskCheck,
)


def test_order_contract_matches_existing_schema_for_key_and_boundaries():
    payload = {
        "symbol": "BTCUSDT",
        "side": "LONG",
        "order_type": "LIMIT",
        "quantity": "0.001",
        "stop_price": "60000",
        "limit_price": "65000",
        # Existing Pydantic schema allows any characters, length 8..128.
        "idempotency_key": "order key!",
    }
    api_request = CreatePaperOrderRequest(**payload)
    domain_request = CreatePaperOrder(
        symbol=api_request.symbol,
        side=api_request.side,
        order_type=api_request.order_type,
        quantity=api_request.quantity,
        stop_price=api_request.stop_price,
        limit_price=api_request.limit_price,
        idempotency_key=api_request.idempotency_key,
    )
    assert domain_request.idempotency_key == api_request.idempotency_key


@pytest.mark.parametrize("key", ["short", "x" * 129])
def test_order_contract_and_api_both_reject_invalid_key_length(key):
    payload = {
        "symbol": "BTCUSDT",
        "side": "LONG",
        "order_type": "LIMIT",
        "quantity": "0.001",
        "stop_price": "60000",
        "limit_price": "65000",
        "idempotency_key": key,
    }
    with pytest.raises(ValidationError):
        CreatePaperOrderRequest(**payload)
    with pytest.raises(ValueError):
        CreatePaperOrder(
            symbol="BTCUSDT",
            side="LONG",
            order_type="LIMIT",
            quantity=Decimal("0.001"),
            stop_price=Decimal("60000"),
            limit_price=Decimal("65000"),
            idempotency_key=key,
        )


def test_portfolio_contract_matches_api_decimal_precision():
    payload = {"initial_balance": "1000.123456789", "currency": "USDT"}
    api_request = CreatePortfolioRequest(**payload)
    domain_request = CreateVirtualPortfolio(
        initial_balance=api_request.initial_balance,
        currency=api_request.currency,
    )
    assert domain_request.initial_balance == api_request.initial_balance


def test_portfolio_contract_matches_api_decimal_precision_near_upper_bound():
    payload = {"initial_balance": "999999999.999999999", "currency": "USDT"}
    api_request = CreatePortfolioRequest(**payload)
    domain_request = CreateVirtualPortfolio(
        initial_balance=api_request.initial_balance,
        currency=api_request.currency,
    )
    assert domain_request.initial_balance == api_request.initial_balance


@pytest.mark.parametrize(
    "payload",
    [
        {"side": "LONG", "entry_price": "100", "stop_price": "99"},
        {"side": "SHORT", "entry_price": "100", "stop_price": "101",
         "round_trip_fee_bps": "10.1234"},
    ],
)
def test_risk_contract_matches_existing_schema_for_valid_inputs(payload):
    api_request = RiskCheckRequest(**payload)
    domain_request = RiskCheck(
        side=api_request.side,
        entry_price=api_request.entry_price,
        stop_price=api_request.stop_price,
        round_trip_fee_bps=api_request.round_trip_fee_bps,
        round_trip_spread_bps=api_request.round_trip_spread_bps,
        round_trip_slippage_bps=api_request.round_trip_slippage_bps,
    )
    assert domain_request.side == api_request.side
