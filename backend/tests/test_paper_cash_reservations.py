from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.db.base import Base
from app.db.models import PaperCashReservationModel, PaperOrderModel, PortfolioModel
from app.db.session import create_database_runtime


@pytest.fixture
def isolated_reservation_state(tmp_path):
    runtime = create_database_runtime(
        f"sqlite:///{tmp_path / 'paper-cash-reservations.sqlite3'}"
    )
    Base.metadata.create_all(bind=runtime.engine)
    try:
        with runtime.session_factory.begin() as session:
            portfolio = PortfolioModel(
                id=str(uuid4()),
                singleton_key=1,
                currency="USDT",
                initial_balance=Decimal("1000"),
            )
            session.add(portfolio)
            session.flush()
            order = PaperOrderModel(
                id=str(uuid4()),
                portfolio_id=portfolio.id,
                symbol="BTCUSDT",
                side="LONG",
                trade_action="BUY",
                order_type="LIMIT",
                quantity=Decimal("0.1"),
                limit_price=Decimal("100"),
                stop_price=Decimal("95"),
                status="AWAITING_PRICE",
                idempotency_key="reservation-test-order",
                created_at=datetime.now(timezone.utc),
            )
            session.add(order)
            session.flush()
            identifiers = (portfolio.id, order.id)
        yield (*identifiers, runtime.session_factory)
    finally:
        runtime.dispose()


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


def test_cash_reservation_is_separate_and_persistable(isolated_reservation_state):
    portfolio_id, order_id, session_factory = isolated_reservation_state
    with session_factory.begin() as session:
        reservation = _reservation(portfolio_id, order_id)
        session.add(reservation)
        session.flush()
        assert reservation.status == "ACTIVE"
        assert reservation.amount == Decimal("10.00000000")
        assert session.query(PaperCashReservationModel).count() == 1


def test_cash_reservation_rejects_duplicate_order(isolated_reservation_state):
    portfolio_id, order_id, session_factory = isolated_reservation_state
    with session_factory.begin() as session:
        session.add(_reservation(portfolio_id, order_id))
    with pytest.raises(IntegrityError):
        with session_factory.begin() as session:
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
def test_cash_reservation_database_constraints(isolated_reservation_state, overrides):
    portfolio_id, order_id, session_factory = isolated_reservation_state
    with pytest.raises(IntegrityError):
        with session_factory.begin() as session:
            session.add(_reservation(portfolio_id, order_id, **overrides))
            session.flush()
