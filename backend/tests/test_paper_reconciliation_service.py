from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine

from app.db.base import Base
from app.db.models import (
    LedgerEntryModel,
    PaperExecutionEventModel,
    PaperFillModel,
    PaperOrderLifecycleModel,
    PaperOrderModel,
    PortfolioModel,
)
from app.services.paper_reconciliation_service import PaperReconciliationService


@pytest.fixture
def reconciliation_context():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    portfolio_id = str(uuid4())
    with factory.begin() as session:
        session.add(PortfolioModel(
            id=portfolio_id,
            singleton_key=1,
            currency="USDT",
            initial_balance=Decimal("1000"),
            created_at=now,
        ))
        session.flush()
        session.add(LedgerEntryModel(
            id=str(uuid4()),
            portfolio_id=portfolio_id,
            order_id=None,
            fill_id=None,
            entry_type="INITIAL_DEPOSIT",
            amount=Decimal("1000"),
            currency="USDT",
            description="Initial PAPER capital",
            idempotency_key="initial-capital-reconciliation-test",
            created_at=now,
        ))
    yield factory, portfolio_id, now
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def add_order(factory, portfolio_id, now, *, status="OPEN", quantity="1"):
    order_id = str(uuid4())
    with factory.begin() as session:
        session.add(PaperOrderModel(
            id=order_id,
            portfolio_id=portfolio_id,
            symbol="BTCUSDT",
            side="LONG",
            trade_action="BUY",
            order_type="LIMIT",
            quantity=Decimal(quantity),
            limit_price=Decimal("60000"),
            stop_price=Decimal("58000"),
            status="AWAITING_PRICE",
            idempotency_key=f"order-{order_id}",
            created_at=now,
        ))
        session.flush()
        session.add(PaperOrderLifecycleModel(
            id=str(uuid4()),
            order_id=order_id,
            status=status,
            version=2 if status != "AWAITING_PRICE" else 1,
            updated_at=now,
        ))
    return order_id


def add_fill(factory, order_id, now, *, sequence, quantity, event_status="PARTIALLY_FILLED"):
    event_id = str(uuid4())
    fill_id = str(uuid4())
    with factory.begin() as session:
        session.add(PaperExecutionEventModel(
            id=event_id,
            order_id=order_id,
            event_type=event_status,
            from_status="OPEN" if sequence == 1 else "PARTIALLY_FILLED",
            to_status=event_status,
            idempotency_key=f"event-{event_id}",
            payload={"test": True},
            created_at=now,
        ))
        session.flush()
        session.add(PaperFillModel(
            id=fill_id,
            order_id=order_id,
            execution_event_id=event_id,
            source_quote_id=None,
            fill_sequence=sequence,
            quantity=Decimal(quantity),
            price=Decimal("60000"),
            quote_quantity=Decimal(quantity) * Decimal("60000"),
            fee_amount=Decimal("0"),
            fee_currency="USDT",
            idempotency_key=f"fill-{fill_id}",
            executed_at=now,
            created_at=now,
        ))
    return fill_id


def issue_codes(report):
    return {issue.code for issue in report.issues}


def test_reconciliation_rejects_filled_order_without_fills(reconciliation_context):
    factory, portfolio_id, now = reconciliation_context
    add_order(factory, portfolio_id, now, status="FILLED", quantity="1")

    report = PaperReconciliationService(factory).reconcile(portfolio_id)

    assert report.status == "INCONSISTENT"
    assert "ORDER_FILL_PROGRESS_MISMATCH" in issue_codes(report)


def test_reconciliation_rejects_fill_quantity_above_order_quantity(reconciliation_context):
    factory, portfolio_id, now = reconciliation_context
    order_id = add_order(factory, portfolio_id, now, status="PARTIALLY_FILLED", quantity="1")
    add_fill(factory, order_id, now, sequence=1, quantity="1.00000001")

    report = PaperReconciliationService(factory).reconcile(portfolio_id)

    assert report.status == "INCONSISTENT"
    assert "ORDER_FILL_PROGRESS_MISMATCH" in issue_codes(report)


def test_reconciliation_rejects_fill_sequence_gap(reconciliation_context):
    factory, portfolio_id, now = reconciliation_context
    order_id = add_order(factory, portfolio_id, now, status="PARTIALLY_FILLED", quantity="1")
    add_fill(factory, order_id, now, sequence=1, quantity="0.2")
    add_fill(factory, order_id, now, sequence=3, quantity="0.2")

    report = PaperReconciliationService(factory).reconcile(portfolio_id)

    assert report.status == "INCONSISTENT"
    assert "FILL_SEQUENCE_GAP" in issue_codes(report)


def test_reconciliation_rejects_open_order_with_fill(reconciliation_context):
    factory, portfolio_id, now = reconciliation_context
    order_id = add_order(factory, portfolio_id, now, status="OPEN", quantity="1")
    add_fill(factory, order_id, now, sequence=1, quantity="0.2")

    report = PaperReconciliationService(factory).reconcile(portfolio_id)

    assert report.status == "INCONSISTENT"
    assert "ORDER_FILL_PROGRESS_MISMATCH" in issue_codes(report)


def test_reconciliation_rejects_fill_event_target_status_mismatch(reconciliation_context):
    factory, portfolio_id, now = reconciliation_context
    order_id = add_order(factory, portfolio_id, now, status="FILLED", quantity="1")
    add_fill(factory, order_id, now, sequence=1, quantity="1", event_status="FILLED")
    with factory.begin() as session:
        event_row = session.scalar(
            select(PaperExecutionEventModel).where(PaperExecutionEventModel.order_id == order_id)
        )
        event_row.to_status = "PARTIALLY_FILLED"

    report = PaperReconciliationService(factory).reconcile(portfolio_id)

    assert report.status == "INCONSISTENT"
    assert "FILL_EXECUTION_EVENT_MISMATCH" in issue_codes(report)
    assert "ORDER_FINAL_EVENT_LIFECYCLE_MISMATCH" in issue_codes(report)
