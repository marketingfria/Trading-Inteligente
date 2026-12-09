from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest

from trading_engine.domain_contracts import (
    CreatePaperOrder,
    CreateVirtualPortfolio,
    RiskCheck,
)


def test_paper_limit_long_contract_accepts_valid_intent():
    request = CreatePaperOrder(
        symbol="BTCUSDT",
        side="LONG",
        order_type="LIMIT",
        quantity=Decimal("0.001"),
        stop_price=Decimal("60000"),
        limit_price=Decimal("65000"),
        idempotency_key="android-order-0001",
    )
    assert request.limit_price == Decimal("65000")


@pytest.mark.parametrize(
    "changes",
    [
        {"limit_price": None},
        {"stop_price": Decimal("65000")},
        {"quantity": Decimal("0")},
        {"symbol": "btc/usdt"},
        {"idempotency_key": "short"},
    ],
)
def test_paper_order_contract_rejects_invalid_values(changes):
    values = {
        "symbol": "BTCUSDT",
        "side": "LONG",
        "order_type": "LIMIT",
        "quantity": Decimal("0.001"),
        "stop_price": Decimal("60000"),
        "limit_price": Decimal("65000"),
        "idempotency_key": "android-order-0001",
    }
    values.update(changes)
    with pytest.raises(ValueError):
        CreatePaperOrder(**values)


def test_risk_contract_is_informational_and_validates_stop_direction():
    request = RiskCheck(
        side="LONG",
        entry_price=Decimal("65000"),
        stop_price=Decimal("64000"),
        round_trip_fee_bps=Decimal("10"),
    )
    assert request.round_trip_fee_bps == Decimal("10")
    with pytest.raises(ValueError):
        RiskCheck(
            side="LONG",
            entry_price=Decimal("65000"),
            stop_price=Decimal("66000"),
        )


def test_virtual_portfolio_is_usdt_only_and_immutable():
    portfolio = CreateVirtualPortfolio()
    assert portfolio.initial_balance == Decimal("1000.00")
    with pytest.raises(FrozenInstanceError):
        portfolio.currency = "BTC"
    with pytest.raises(ValueError):
        CreateVirtualPortfolio(currency="BTC")


def test_domain_contract_module_imports_without_pydantic():
    import subprocess
    import sys

    subprocess.run(
        [sys.executable, "-c", "import sys; import trading_engine.domain_contracts; assert 'pydantic' not in sys.modules"],
        check=True,
    )
