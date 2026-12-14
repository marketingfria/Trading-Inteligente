from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, func, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.models import (
    MarketQuoteModel,
    PaperExecutionEventModel,
    PaperFillModel,
    PaperOrderModel,
    PortfolioModel,
)


@pytest.fixture
def execution_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    @event.listens_for(engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    now = datetime(2026, 12, 7, tzinfo=timezone.utc)
    portfolio_id = str(uuid4())
    order_id = str(uuid4())
    quote_id = str(uuid4())
    event_id = str(uuid4())
    with factory.begin() as session:
        session.add(PortfolioModel(
            id=portfolio_id,
            singleton_key=1,
            currency="USDT",
            initial_balance=Decimal("1000"),
            created_at=now,
        ))
        # Persist the portfolio before its dependent paper order (no ORM relationship).
        session.flush()
        session.add(PaperOrderModel(
            id=order_id,
            portfolio_id=portfolio_id,
            symbol="BTCUSDT",
            side="LONG",
            trade_action="BUY",
            order_type="LIMIT",
            quantity=Decimal("0.01000000"),
            limit_price=Decimal("60000.00000000"),
            stop_price=Decimal("58000.00000000"),
            status="AWAITING_PRICE",
            idempotency_key="order-create-001",
            created_at=now,
        ))
        # The models intentionally use explicit foreign keys without ORM
        # relationships; flush the parent rows before inserting dependent events.
        session.flush()
        session.add(MarketQuoteModel(
            id=quote_id,
            symbol="BTCUSDT",
            provider="TEST",
            bid_price=Decimal("59999"),
            ask_price=Decimal("60000"),
            last_price=Decimal("59999.5"),
            source_event_at=now,
            received_at=now,
        ))
        session.flush()
        session.add(PaperExecutionEventModel(
            id=event_id,
            order_id=order_id,
            event_type="PARTIALLY_FILLED",
            from_status="OPEN",
            to_status="PARTIALLY_FILLED",
            idempotency_key="execution-event-001",
            payload={"reason": "automated-test"},
            created_at=now,
        ))
    yield factory, order_id, quote_id, event_id, now
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_paper_fill_persists_against_order_event_and_quote(execution_db):
    factory, order_id, quote_id, event_id, now = execution_db
    fill_id = str(uuid4())
    with factory.begin() as session:
        session.add(PaperFillModel(
            id=fill_id,
            order_id=order_id,
            execution_event_id=event_id,
            source_quote_id=quote_id,
            fill_sequence=1,
            quantity=Decimal("0.00400000"),
            price=Decimal("60000.00000000"),
            quote_quantity=Decimal("240.00000000"),
            fee_amount=Decimal("0.24000000"),
            fee_currency="USDT",
            idempotency_key="paper-fill-001",
            executed_at=now,
            created_at=now,
        ))
    with factory() as session:
        fill = session.get(PaperFillModel, fill_id)
        assert fill is not None
        assert fill.order_id == order_id
        assert fill.execution_event_id == event_id
        assert fill.source_quote_id == quote_id
        assert fill.quantity == Decimal("0.00400000")
        assert session.scalar(select(func.count()).select_from(PaperFillModel)) == 1


def test_paper_fill_idempotency_key_is_unique(execution_db):
    factory, order_id, quote_id, event_id, now = execution_db
    def row(fill_id, sequence):
        return PaperFillModel(
            id=fill_id,
            order_id=order_id,
            execution_event_id=event_id,
            source_quote_id=quote_id,
            fill_sequence=sequence,
            quantity=Decimal("0.001"),
            price=Decimal("60000"),
            quote_quantity=Decimal("60"),
            fee_amount=Decimal("0"),
            fee_currency="USDT",
            idempotency_key="same-fill-key",
            executed_at=now,
            created_at=now,
        )
    with factory.begin() as session:
        session.add(row(str(uuid4()), 1))
    with pytest.raises(IntegrityError):
        with factory.begin() as session:
            session.add(row(str(uuid4()), 2))


def test_paper_fill_rejects_nonpositive_quantity(execution_db):
    factory, order_id, quote_id, event_id, now = execution_db
    with pytest.raises(IntegrityError):
        with factory.begin() as session:
            session.add(PaperFillModel(
                id=str(uuid4()),
                order_id=order_id,
                execution_event_id=event_id,
                source_quote_id=quote_id,
                fill_sequence=1,
                quantity=Decimal("0"),
                price=Decimal("60000"),
                quote_quantity=Decimal("60"),
                fee_amount=Decimal("0"),
                fee_currency="USDT",
                idempotency_key="invalid-fill-quantity",
                executed_at=now,
                created_at=now,
            ))



def test_fill_cannot_reference_an_event_from_another_order(execution_db):
    factory, order_id, quote_id, event_id, now = execution_db
    other_order_id = str(uuid4())
    other_event_id = str(uuid4())
    with factory.begin() as session:
        original = session.get(PaperOrderModel, order_id)
        session.add(PaperOrderModel(
            id=other_order_id,
            portfolio_id=original.portfolio_id,
            symbol="ETHUSDT",
            side="LONG",
            order_type="LIMIT",
            quantity=Decimal("0.10000000"),
            limit_price=Decimal("2000"),
            stop_price=Decimal("1900"),
            status="AWAITING_PRICE",
            idempotency_key="order-create-002",
            created_at=now,
        ))
        session.flush()
        session.add(PaperExecutionEventModel(
            id=other_event_id,
            order_id=other_order_id,
            event_type="ORDER_OPENED",
            from_status="AWAITING_PRICE",
            to_status="OPEN",
            idempotency_key="execution-event-002",
            payload={"reason": "automated-test"},
            created_at=now,
        ))
    with pytest.raises(IntegrityError):
        with factory.begin() as session:
            session.add(PaperFillModel(
                id=str(uuid4()),
                order_id=order_id,
                execution_event_id=other_event_id,
                source_quote_id=quote_id,
                fill_sequence=1,
                quantity=Decimal("0.001"),
                price=Decimal("60000"),
                quote_quantity=Decimal("60"),
                fee_amount=Decimal("0"),
                fee_currency="USDT",
                idempotency_key="cross-order-fill",
                executed_at=now,
                created_at=now,
            ))
