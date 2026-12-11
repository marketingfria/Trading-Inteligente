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
    PaperOrderLifecycleModel,
    PaperOrderModel,
    PortfolioModel,
)
from app.db.session import create_database_runtime
from app.services.paper_cash_estimate_service import (
    AmbiguousApprovedCostPolicyError,
    CostPolicyNotApprovedError,
    PaperCashEstimateService,
    UnsupportedCashEstimateOrderError,
)


@pytest.fixture
def cash_estimate_state(tmp_path):
    runtime = create_database_runtime(
        f"sqlite:///{tmp_path / 'paper-cash-estimate.sqlite3'}"
    )
    Base.metadata.create_all(bind=runtime.engine)
    with runtime.session_factory.begin() as session:
        symbol = f"BTC{uuid4().hex[:8].upper()}USDT"
        portfolio = PortfolioModel(
            id=str(uuid4()), singleton_key=1, currency="USDT",
            initial_balance=Decimal("1000"),
        )
        session.add(portfolio)
        session.flush()
        order = PaperOrderModel(
            id=str(uuid4()), portfolio_id=portfolio.id, symbol=symbol,
            side="LONG", trade_action="BUY", order_type="LIMIT", quantity=Decimal("0.1"),
            limit_price=Decimal("100"), stop_price=Decimal("95"),
            status="AWAITING_PRICE", idempotency_key="cash-estimate-order",
            created_at=datetime.now(timezone.utc),
        )
        session.add(order)
        session.flush()
        session.add(PaperOrderLifecycleModel(
            id=str(uuid4()), order_id=order.id, status="AWAITING_PRICE",
            version=1, updated_at=datetime.now(timezone.utc),
        ))
        ids = (portfolio.id, order.id, symbol)
    try:
        yield (*ids, runtime.session_factory)
    finally:
        runtime.dispose()


def _policy(symbol, **overrides):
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
    _, order_id, symbol, session_factory = cash_estimate_state
    policy = _policy(symbol)
    with session_factory.begin() as session:
        session.add(policy)

    estimate = PaperCashEstimateService(session_factory).estimate_for_order(__import__("uuid").UUID(order_id))

    assert estimate.policy_id == __import__("uuid").UUID(policy.id)
    assert estimate.policy_version == 1
    assert estimate.notional == Decimal("10.00000000")
    assert estimate.fee_allowance == Decimal("0.01000000")
    assert estimate.slippage_allowance == Decimal("0.02000000")
    assert estimate.required_cash == Decimal("10.03000000")


def test_estimate_fails_closed_without_approved_policy(cash_estimate_state):
    _, order_id, symbol, session_factory = cash_estimate_state
    with session_factory.begin() as session:
        session.add(_policy(symbol, status="DRAFT", approved_at=None, approved_by=None, approval_reason=None))

    with pytest.raises(CostPolicyNotApprovedError):
        PaperCashEstimateService(session_factory).estimate_for_order(__import__("uuid").UUID(order_id))


def test_database_rejects_two_approved_policies_for_same_market(cash_estimate_state):
    from sqlalchemy.exc import IntegrityError

    _, _, symbol, session_factory = cash_estimate_state
    with session_factory.begin() as session:
        session.add(_policy(symbol, version=1))
    with pytest.raises(IntegrityError):
        with session_factory.begin() as session:
            session.add(_policy(symbol, version=2))


@pytest.mark.parametrize(
    "changes",
    [
        {"side": "SHORT"},
        {"trade_action": "SELL"},
        {"order_type": "MARKET", "limit_price": None},
        {"symbol": "BTCUSDC"},
    ],
)
def test_estimate_rejects_non_long_limit_usdt_orders(cash_estimate_state, changes):
    _, order_id, _, session_factory = cash_estimate_state
    with session_factory.begin() as session:
        order = session.scalar(select(PaperOrderModel).where(PaperOrderModel.id == order_id))
        for key, value in changes.items():
            setattr(order, key, value)

    with pytest.raises(UnsupportedCashEstimateOrderError):
        PaperCashEstimateService(session_factory).estimate_for_order(__import__("uuid").UUID(order_id))


def test_estimate_is_read_only_and_creates_no_reservation_or_ledger_entry(cash_estimate_state):
    _, order_id, symbol, session_factory = cash_estimate_state
    with session_factory.begin() as session:
        session.add(_policy(symbol))

    before = None
    with session_factory() as session:
        before = (
            session.query(PaperCashReservationModel).count(),
            session.query(LedgerEntryModel).count(),
        )

    PaperCashEstimateService(session_factory).estimate_for_order(__import__("uuid").UUID(order_id))

    with session_factory() as session:
        after = (
            session.query(PaperCashReservationModel).count(),
            session.query(LedgerEntryModel).count(),
        )
    assert after == before == (0, 0)


def test_estimate_uses_lifecycle_not_legacy_order_status(cash_estimate_state):
    _, order_id, symbol, session_factory = cash_estimate_state
    with session_factory.begin() as session:
        session.add(_policy(symbol))
        order = session.get(PaperOrderModel, order_id)
        order.status = "CANCELLED"

    estimate = PaperCashEstimateService(session_factory).estimate_for_order(
        __import__("uuid").UUID(order_id)
    )
    assert estimate.order_id == __import__("uuid").UUID(order_id)


def test_estimate_fails_closed_when_lifecycle_is_missing(cash_estimate_state):
    _, order_id, _, session_factory = cash_estimate_state
    with session_factory.begin() as session:
        lifecycle = session.scalar(
            select(PaperOrderLifecycleModel).where(
                PaperOrderLifecycleModel.order_id == order_id
            )
        )
        session.delete(lifecycle)

    with pytest.raises(UnsupportedCashEstimateOrderError):
        PaperCashEstimateService(session_factory).estimate_for_order(
            __import__("uuid").UUID(order_id)
        )
