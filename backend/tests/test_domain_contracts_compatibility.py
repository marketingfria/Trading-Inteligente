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
        "trade_action": "BUY",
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
        trade_action=api_request.trade_action,
        order_type=api_request.order_type,
        quantity=api_request.quantity,
        stop_price=api_request.stop_price,
        limit_price=api_request.limit_price,
        idempotency_key=api_request.idempotency_key,
    )
    assert domain_request.idempotency_key == api_request.idempotency_key


@pytest.mark.parametrize(
    ("side", "trade_action"),
    [("LONG", "SELL"), ("SHORT", "BUY")],
)
def test_api_rejects_sell_and_short_until_spot_sell_is_supported(side, trade_action):
    with pytest.raises(ValidationError):
        CreatePaperOrderRequest(
            symbol="BTCUSDT", side=side, trade_action=trade_action,
            order_type="MARKET", quantity="0.001", stop_price="60000",
            idempotency_key="unsupported-order-001",
        )


@pytest.mark.parametrize("key", ["short", "x" * 129])
def test_order_contract_and_api_both_reject_invalid_key_length(key):
    payload = {
        "symbol": "BTCUSDT",
        "side": "LONG",
        "trade_action": "BUY",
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
            trade_action="BUY",
            order_type="LIMIT",
            quantity=Decimal("0.001"),
            stop_price=Decimal("60000"),
            limit_price=Decimal("65000"),
            idempotency_key=key,
        )


def test_portfolio_contract_matches_api_decimal_precision():
    payload = {"initial_balance": "1000.12345678", "currency": "USDT"}
    api_request = CreatePortfolioRequest(**payload)
    domain_request = CreateVirtualPortfolio(
        initial_balance=api_request.initial_balance,
        currency=api_request.currency,
    )
    assert domain_request.initial_balance == api_request.initial_balance


def test_portfolio_contract_matches_api_decimal_precision_near_upper_bound():
    payload = {"initial_balance": "999999999.99999999", "currency": "USDT"}
    api_request = CreatePortfolioRequest(**payload)
    domain_request = CreateVirtualPortfolio(
        initial_balance=api_request.initial_balance,
        currency=api_request.currency,
    )
    assert domain_request.initial_balance == api_request.initial_balance


@pytest.mark.parametrize("value", ["1000.123456789", "999999999.999999999"])
def test_portfolio_api_and_domain_reject_precision_beyond_numeric_storage(value):
    with pytest.raises(ValidationError):
        CreatePortfolioRequest(initial_balance=value, currency="USDT")
    with pytest.raises(ValueError, match="8 decimales"):
        CreateVirtualPortfolio(initial_balance=Decimal(value), currency="USDT")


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



@pytest.mark.parametrize(
    ("symbol", "side", "order_type", "quantity", "stop_price", "limit_price"),
    [
        ("AB", "LONG", "MARKET", "0.00000001", "0.00000001", None),
        ("A" * 32, "LONG", "LIMIT", "9999999999999999.99999999",
         "64000", "65000"),
    ],
)
def test_order_contract_accepts_api_valid_side_type_and_numeric_boundaries(
    symbol, side, order_type, quantity, stop_price, limit_price
):
    payload = {
        "symbol": symbol,
        "side": side,
        "trade_action": "BUY",
        "order_type": order_type,
        "quantity": quantity,
        "stop_price": stop_price,
        "limit_price": limit_price,
        "idempotency_key": "compat-valid-boundary",
    }
    api = CreatePaperOrderRequest(**payload)
    domain = CreatePaperOrder(
        symbol=api.symbol,
        side=api.side,
        trade_action=api.trade_action,
        order_type=api.order_type,
        quantity=api.quantity,
        stop_price=api.stop_price,
        limit_price=api.limit_price,
        idempotency_key=api.idempotency_key,
    )
    assert domain == CreatePaperOrder(
        symbol=api.symbol,
        side=api.side,
        trade_action=api.trade_action,
        order_type=api.order_type,
        quantity=api.quantity,
        stop_price=api.stop_price,
        limit_price=api.limit_price,
        idempotency_key=api.idempotency_key,
    )


def test_risk_contract_accepts_each_cost_field_at_api_upper_boundary():
    payload = {
        "side": "LONG",
        "entry_price": "9999999999999999.99999999",
        "stop_price": "9999999999999998.99999999",
        "round_trip_fee_bps": "1000.0000",
        "round_trip_spread_bps": "1000.0000",
        "round_trip_slippage_bps": "1000.0000",
    }
    api = RiskCheckRequest(**payload)
    domain = RiskCheck(
        side=api.side,
        entry_price=api.entry_price,
        stop_price=api.stop_price,
        round_trip_fee_bps=api.round_trip_fee_bps,
        round_trip_spread_bps=api.round_trip_spread_bps,
        round_trip_slippage_bps=api.round_trip_slippage_bps,
    )
    assert domain == RiskCheck(
        side=api.side,
        entry_price=api.entry_price,
        stop_price=api.stop_price,
        round_trip_fee_bps=api.round_trip_fee_bps,
        round_trip_spread_bps=api.round_trip_spread_bps,
        round_trip_slippage_bps=api.round_trip_slippage_bps,
    )


def test_portfolio_contract_accepts_exact_api_maximum():
    api = CreatePortfolioRequest(initial_balance="1000000000", currency="USDT")
    domain = CreateVirtualPortfolio(
        initial_balance=api.initial_balance,
        currency=api.currency,
    )
    assert domain.initial_balance == api.initial_balance

def _domain_order(payload):
    return CreatePaperOrder(
        symbol=payload.get("symbol", "BTCUSDT"),
        side=payload.get("side", "LONG"),
        trade_action=payload.get("trade_action", "BUY"),
        order_type=payload.get("order_type", "LIMIT"),
        quantity=Decimal(str(payload.get("quantity", "0.001"))),
        stop_price=Decimal(str(payload.get("stop_price", "60000"))),
        limit_price=(
            None if payload.get("limit_price", "65000") is None
            else Decimal(str(payload.get("limit_price", "65000")))
        ),
        idempotency_key=payload.get("idempotency_key", "compat-order-001"),
    )


@pytest.mark.parametrize(
    "change",
    [
        {"symbol": "A"},
        {"symbol": "btcusdt"},
        {"symbol": "BTC/USDT"},
        {"quantity": "10000000000000000"},
        {"quantity": "0.000000001"},
        {"stop_price": "0.000000001"},
        {"limit_price": "0.000000001"},
        {"limit_price": None},
        {"order_type": "MARKET", "limit_price": "65000"},
        {"stop_price": "65000"},
        {"side": "INVALID"},
        {"order_type": "STOP"},
    ],
)
def test_order_contract_and_api_reject_the_same_invalid_inputs(change):
    payload = {
        "symbol": "BTCUSDT",
        "side": "LONG",
        "trade_action": "BUY",
        "order_type": "LIMIT",
        "quantity": "0.001",
        "stop_price": "60000",
        "limit_price": "65000",
        "idempotency_key": "compat-order-001",
    }
    payload.update(change)
    with pytest.raises((ValidationError, ValueError)):
        CreatePaperOrderRequest(**payload)
    with pytest.raises(ValueError):
        _domain_order(payload)


@pytest.mark.parametrize(
    "payload",
    [
        {"side": "LONG", "entry_price": "0.000000001", "stop_price": "0.0000000001"},
        {"side": "LONG", "entry_price": "100", "stop_price": "100"},
        {"side": "SHORT", "entry_price": "100", "stop_price": "99"},
        {"side": "LONG", "entry_price": "100", "stop_price": "99",
         "round_trip_fee_bps": "1000.0001"},
        {"side": "LONG", "entry_price": "100", "stop_price": "99",
         "round_trip_fee_bps": "0.00001"},
        {"side": "LONG", "entry_price": "100", "stop_price": "99",
         "round_trip_fee_bps": "9999.9999"},
    ],
)
def test_risk_contract_and_api_reject_the_same_invalid_inputs(payload):
    with pytest.raises(ValidationError):
        RiskCheckRequest(**payload)
    values = {
        "side": payload["side"],
        "entry_price": Decimal(payload["entry_price"]),
        "stop_price": Decimal(payload["stop_price"]),
        "round_trip_fee_bps": Decimal(payload.get("round_trip_fee_bps", "0")),
        "round_trip_spread_bps": Decimal(payload.get("round_trip_spread_bps", "0")),
        "round_trip_slippage_bps": Decimal(payload.get("round_trip_slippage_bps", "0")),
    }
    with pytest.raises(ValueError):
        RiskCheck(**values)


@pytest.mark.parametrize(
    "payload",
    [
        {"initial_balance": "0", "currency": "USDT"},
        {"initial_balance": "1000000000.0000000001", "currency": "USDT"},
        {"initial_balance": "1000", "currency": "BTC"},
    ],
)
def test_portfolio_contract_and_api_reject_the_same_invalid_inputs(payload):
    with pytest.raises(ValidationError):
        CreatePortfolioRequest(**payload)
    with pytest.raises(ValueError):
        CreateVirtualPortfolio(
            initial_balance=Decimal(payload["initial_balance"]),
            currency=payload["currency"],
        )


def test_order_and_risk_contracts_accept_numeric_precision_boundaries():
    order_payload = {
        "symbol": "BTCUSDT",
        "side": "LONG",
        "trade_action": "BUY",
        "order_type": "LIMIT",
        "quantity": "9999999999999999.99999999",
        "stop_price": "60000.00000000",
        "limit_price": "65000.00000000",
        "idempotency_key": "compat-order-boundary",
    }
    api_order = CreatePaperOrderRequest(**order_payload)
    domain_order = _domain_order(order_payload)
    assert domain_order.quantity == api_order.quantity

    risk_payload = {
        "side": "LONG",
        "entry_price": "100.00000000",
        "stop_price": "99.00000000",
        "round_trip_fee_bps": "1000.0000",
    }
    api_risk = RiskCheckRequest(**risk_payload)
    domain_risk = RiskCheck(
        side=api_risk.side,
        entry_price=api_risk.entry_price,
        stop_price=api_risk.stop_price,
        round_trip_fee_bps=api_risk.round_trip_fee_bps,
        round_trip_spread_bps=api_risk.round_trip_spread_bps,
        round_trip_slippage_bps=api_risk.round_trip_slippage_bps,
    )
    assert domain_risk.round_trip_fee_bps == api_risk.round_trip_fee_bps
