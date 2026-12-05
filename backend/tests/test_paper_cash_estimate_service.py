from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db.base import Base
from app.db.models import (
    LedgerEntryModel,
    PaperCashReservationModel,
    PaperCostPolicyModel,
    PaperOrderModel,
    PortfolioModel,
)
from app.db.session import SessionLocal, engine
from app.services.paper_cash_estimate_service import (
    AmbiguousApprovedCostPolicyError,
    CostPolicyNotApprovedError,
    PaperCashEstimateService,
    UnsupportedCashEstimateOrderError,
)
from app.services.portfolio_service import portfolio_service


@pytest.fixture(autouse=True)
def cash_estimate_state():
    Base.metadata.create_all(bind=engine)
    portfolio_service.reset_for_tests()
    with SessionLocal.begin() as session:
        session.query(PaperCostPolicyModel).delete()
        portfolio = PortfolioModel(
            id=str(uuid4()), singleton_key=1, currency="USDT",
            initial_balance=Decimal("1000"),
        )
        session.add(portfolio)
        session.flush()
        order = PaperOrderModel(
            id=str(uuid4()), portfolio_id=portfolio.id, symbol="BTCUSDT",
            side="LONG", order_type="LIMIT", quantity=Decimal("0.1"),
            limit_price=Decimal("100"), stop_price=Decimal("95"),
            status="AWAITING_PRICE", idempotency_key="cash-estimate-order",
            created_at=datetime.now(timezone.utc),
        )
        session.add(order)
        session.flush()
        ids = (portfolio.id, order.id)
    yield ids
    with SessionLocal.begin() as session:
        session.query(PaperCostPolicyModel).delete()
    portfolio_service.reset_for_tests()


def _policy(symbol="BTCUSDT", **overrides):
    values = {
        "id": str(uuid4()),
        "symbol": symbol,
        "quote_currency": "USDT",
        "version": 1,
        "fee_rate": Decimal("0.0010000000"),
        "slippage_buffer_rate": Decimal("0.0020000000"),
        "status": "APPROVED",
        "created_at": datetime.now(timezone.utc),
        "approved_at": datetime.now(timezone.utc),
        "approved_by": "internal-test-operator",
        "approval_reason": "Validated paper cost assumptions for test.",
    }
    values.update(overrides)
    return PaperCostPolicyModel(**values)


def test_estimate_uses_exactly_one_approved_policy_and_rounds_up(cash_estimate_state):
    _, order_id = cash_estimate_state
    policy = _policy()
    with SessionLocal.begin() as session:
        session.add(policy)

    estimate = PaperCashEstimateService().estimate_for_order(__import__("uuid").UUID(order_id))

    assert estimate.policy_id == __import__("uuid").UUID(policy.id)
    assert estimate.policy_version == 1
    assert estimate.notional == Decimal("10.00000000")
    assert estimate.fee_allowance == Decimal("0.01000000")
    assert estimate.slippage_allowance == Decimal("0.02000000")
    assert estimate.required_cash == Decimal("10.03000000")


def test_estimate_fails_closed_without_approved_policy(cash_estimate_state):
    _, order_id = cash_estimate_state
    with SessionLocal.begin() as session:
        session.add(_policy(status="DRAFT", approved_at=None))

    with pytest.raises(CostPolicyNotApprovedError):
        PaperCashEstimateService().estimate_for_order(__import__("uuid").UUID(order_id))


def test_estimate_fails_closed_when_approved_policy_is_ambiguous(cash_estimate_state):
    _, order_id = cash_estimate_state
    with SessionLocal.begin() as session:
        session.add(_policy(version=1))
        session.add(_policy(version=2))

    with pytest.raises(AmbiguousApprovedCostPolicyError):
        PaperCashEstimateService().estimate_for_order(__import__("uuid").UUID(order_id))


@pytest.mark.parametrize(
    "changes",
    [
        {"side": "SHORT"},
        {"order_type": "MARKET", "limit_price": None},
        {"symbol": "BTCUSDC"},
    ],
)
def test_estimate_rejects_non_long_limit_usdt_orders(cash_estimate_state, changes):
    _, order_id = cash_estimate_state
    with SessionLocal.begin() as session:
        order = session.scalar(select(PaperOrderModel).where(PaperOrderModel.id == order_id))
        for key, value in changes.items():
            setattr(order, key, value)

    with pytest.raises(UnsupportedCashEstimateOrderError):
        PaperCashEstimateService().estimate_for_order(__import__("uuid").UUID(order_id))


def test_estimate_is_read_only_and_creates_no_reservation_or_ledger_entry(cash_estimate_state):
    _, order_id = cash_estimate_state
    with SessionLocal.begin() as session:
        session.add(_policy())

    before = None
    with SessionLocal() as session:
        before = (
            session.query(PaperCashReservationModel).count(),
            session.query(LedgerEntryModel).count(),
        )

    PaperCashEstimateService().estimate_for_order(__import__("uuid").UUID(order_id))

    with SessionLocal() as session:
        after = (
            session.query(PaperCashReservationModel).count(),
            session.query(LedgerEntryModel).count(),
        )
    assert after == before == (0, 0)
