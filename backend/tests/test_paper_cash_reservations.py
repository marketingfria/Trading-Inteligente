from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.db.base import Base
from app.db.models import PaperCashReservationModel, PaperOrderModel, PortfolioModel
from app.db.session import SessionLocal, engine
from app.services.portfolio_service import portfolio_service


@pytest.fixture(autouse=True)
def reset_reservation_state():
    Base.metadata.create_all(bind=engine)
    portfolio_service.reset_for_tests()
    with SessionLocal.begin() as session:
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
            status="AWAITING_PRICE", idempotency_key="reservation-test-order",
            created_at=datetime.now(timezone.utc),
        )
        session.add(order)
        session.flush()
        yield_ids = (portfolio.id, order.id)
    yield yield_ids
    portfolio_service.reset_for_tests()


def _reservation(portfolio_id: str, order_id: str, **overrides):
    values = {
        "id": str(uuid4()),
        "portfolio_id": portfolio_id,
        "order_id": order_id,
        "amount": Decimal("10"),
        "currency": "USDT",
        "status": "ACTIVE",
        "idempotency_key": "reservation-idempotency-key",
        "created_at": datetime.now(timezone.utc),
        "resolved_at": None,
    }
    values.update(overrides)
    return PaperCashReservationModel(**values)


def test_cash_reservation_is_separate_and_persistable(reset_reservation_state):
    portfolio_id, order_id = reset_reservation_state
    with SessionLocal.begin() as session:
        reservation = _reservation(portfolio_id, order_id)
        session.add(reservation)
        session.flush()
        assert reservation.status == "ACTIVE"
        assert reservation.amount == Decimal("10.00000000")
        assert session.query(PaperCashReservationModel).count() == 1


def test_cash_reservation_rejects_duplicate_order(reset_reservation_state):
    portfolio_id, order_id = reset_reservation_state
    with SessionLocal.begin() as session:
        session.add(_reservation(portfolio_id, order_id))
    with pytest.raises(IntegrityError):
        with SessionLocal.begin() as session:
            session.add(_reservation(
                portfolio_id, order_id,
                id=str(uuid4()), idempotency_key="second-reservation-key",
            ))
            session.flush()


@pytest.mark.parametrize(
    "overrides",
    [
        {"amount": Decimal("0")},
        {"status": "UNKNOWN"},
        {"status": "RELEASED", "resolved_at": None},
        {"status": "ACTIVE", "resolved_at": datetime.now(timezone.utc)},
    ],
)
def test_cash_reservation_database_constraints(reset_reservation_state, overrides):
    portfolio_id, order_id = reset_reservation_state
    with pytest.raises(IntegrityError):
        with SessionLocal.begin() as session:
            session.add(_reservation(portfolio_id, order_id, **overrides))
            session.flush()
