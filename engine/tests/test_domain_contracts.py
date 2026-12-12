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
        trade_action="BUY",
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
        "trade_action": "BUY",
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
    with pytest.raises(ValueError, match="máximo 8 decimales"):
        CreateVirtualPortfolio(initial_balance=Decimal("1000.000000001"))
    assert CreateVirtualPortfolio(initial_balance=Decimal("1000.00000000")).initial_balance == Decimal("1000.00000000")


def test_domain_contract_module_imports_without_pydantic():
    import subprocess
    import sys

    subprocess.run(
        [sys.executable, "-c", "import sys; import trading_engine.domain_contracts; assert 'pydantic' not in sys.modules"],
        check=True,
    )


def test_apply_paper_fill_contract_accepts_valid_usdt_fill_and_is_immutable():
    from datetime import datetime, timezone
    from uuid import uuid4

    from trading_engine.domain_contracts import ApplyPaperFill

    fill = ApplyPaperFill(
        order_id=str(uuid4()),
        source_quote_id=str(uuid4()),
        fill_sequence=1,
        quantity=Decimal("0.001"),
        price=Decimal("60000"),
        quote_quantity=Decimal("60"),
        fee_amount=Decimal("0.06"),
        fee_currency="USDT",
        idempotency_key="paper-fill-0001",
        executed_at=datetime(2026, 12, 9, tzinfo=timezone.utc),
    )
    assert fill.quote_quantity == fill.quantity * fill.price
    with pytest.raises(FrozenInstanceError):
        fill.fill_sequence = 2


@pytest.mark.parametrize(
    "changes",
    [
        {"fill_sequence": 0},
        {"fill_sequence": True},
        {"quantity": Decimal("0")},
        {"price": Decimal("NaN")},
        {"quote_quantity": Decimal("59.99")},
        {"fee_amount": Decimal("-0.01")},
        {"fee_amount": Decimal("NaN")},
        {"fee_currency": "BTC"},
        {"order_id": "not-a-uuid"},
        {"source_quote_id": "not-a-uuid"},
        {"idempotency_key": "short"},
    ],
)
def test_apply_paper_fill_contract_rejects_invalid_values(changes):
    from datetime import datetime, timezone
    from uuid import uuid4

    from trading_engine.domain_contracts import ApplyPaperFill

    values = {
        "order_id": str(uuid4()),
        "source_quote_id": str(uuid4()),
        "fill_sequence": 1,
        "quantity": Decimal("0.001"),
        "price": Decimal("60000"),
        "quote_quantity": Decimal("60"),
        "fee_amount": Decimal("0.06"),
        "fee_currency": "USDT",
        "idempotency_key": "paper-fill-0001",
        "executed_at": datetime(2026, 12, 9, tzinfo=timezone.utc),
    }
    values.update(changes)
    with pytest.raises(ValueError):
        ApplyPaperFill(**values)


def test_apply_paper_fill_contract_rejects_naive_execution_time():
    from datetime import datetime
    from uuid import uuid4

    from trading_engine.domain_contracts import ApplyPaperFill

    with pytest.raises(ValueError):
        ApplyPaperFill(
            order_id=str(uuid4()),
            source_quote_id=str(uuid4()),
            fill_sequence=1,
            quantity=Decimal("0.001"),
            price=Decimal("60000"),
            quote_quantity=Decimal("60"),
            fee_amount=Decimal("0.06"),
            fee_currency="USDT",
            idempotency_key="paper-fill-0001",
            executed_at=datetime(2026, 12, 9),
        )


def test_apply_paper_fill_contract_rejects_timezone_without_utc_offset():
    from datetime import datetime, tzinfo
    from uuid import uuid4

    from trading_engine.domain_contracts import ApplyPaperFill

    class InvalidTimezone(tzinfo):
        def utcoffset(self, dt):
            return None

    with pytest.raises(ValueError, match="zona horaria válida"):
        ApplyPaperFill(
            order_id=str(uuid4()),
            source_quote_id=str(uuid4()),
            fill_sequence=1,
            quantity=Decimal("0.001"),
            price=Decimal("60000"),
            quote_quantity=Decimal("60"),
            fee_amount=Decimal("0.06"),
            fee_currency="USDT",
            idempotency_key="paper-fill-0001",
            executed_at=datetime(2026, 12, 9, tzinfo=InvalidTimezone()),
        )
