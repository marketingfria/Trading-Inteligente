from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.models import (
    PaperCashReservationModel,
    PaperExecutionEventModel,
    PaperOrderEventModel,
    PaperOrderLifecycleModel,
    PaperOrderModel,
    PortfolioModel,
)
from app.services.paper_order_service import (
    PaperOrderIdempotencyConflictError,
    PaperOrderReservationInvariantError,
    PaperOrderService,
)
from trading_engine.domain_contracts import CancelPaperOrder, CreatePaperOrder


@pytest.fixture
def paper_order_runtime():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    portfolio_id = str(uuid4())
    with factory.begin() as session:
        session.add(PortfolioModel(
            id=portfolio_id,
            singleton_key=1,
            currency="USDT",
            initial_balance=Decimal("1000"),
        ))
    yield factory, PaperOrderService(factory)
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _order(*, quantity="0.001", key="paper-create-001"):
    return CreatePaperOrder(
        symbol="BTCUSDT",
        side="LONG",
        trade_action="BUY",
        order_type="LIMIT",
        quantity=Decimal(quantity),
        stop_price=Decimal("60000"),
        limit_price=Decimal("65000"),
        idempotency_key=key,
    )


def test_create_paper_order_persists_intent_without_risk_approval_or_reservation(paper_order_runtime):
    factory, service = paper_order_runtime

    result = service.create(_order())

    assert result.decision == "CREATED"
    assert result.status == "AWAITING_PRICE"
    assert result.risk_decision == "NOT_EVALUATED"
    with factory() as session:
        order = session.get(PaperOrderModel, str(result.order_id))
        event = session.scalar(select(PaperOrderEventModel).where(
            PaperOrderEventModel.order_id == str(result.order_id)
        ))
        reservation = session.scalar(select(PaperCashReservationModel).where(
            PaperCashReservationModel.order_id == str(result.order_id)
        ))
        lifecycle = session.scalar(select(PaperOrderLifecycleModel).where(
            PaperOrderLifecycleModel.order_id == str(result.order_id)
        ))
        assert order is not None
        assert lifecycle is not None
        assert lifecycle.status == "AWAITING_PRICE"
        assert lifecycle.version == 1
        assert event is not None
        assert event.action == "CREATED"
        assert event.payload["risk_decision"] == "NOT_EVALUATED"
        assert event.payload["reserved_exposure"] == "0"
        assert event.payload["request"] == {
            "symbol": "BTCUSDT",
            "side": "LONG",
            "trade_action": "BUY",
            "order_type": "LIMIT",
            "quantity": "0.001",
            "stop_price": "60000",
            "limit_price": "65000",
            "idempotency_key": "paper-create-001",
        }
        assert reservation is None


def test_create_paper_order_rejects_sell_and_short_until_spot_sell_is_supported(paper_order_runtime):
    _factory, service = paper_order_runtime
    with pytest.raises(ValueError, match="BUY \\+ LONG"):
        service.create(CreatePaperOrder(
            symbol="BTCUSDT", side="LONG", trade_action="SELL",
            order_type="MARKET", quantity=Decimal("0.001"),
            stop_price=Decimal("60000"), idempotency_key="sell-order-0001",
        ))
    with pytest.raises(ValueError, match="BUY \\+ LONG"):
        service.create(CreatePaperOrder(
            symbol="BTCUSDT", side="SHORT", trade_action="BUY",
            order_type="MARKET", quantity=Decimal("0.001"),
            stop_price=Decimal("66000"), idempotency_key="short-order-0001",
        ))


def test_create_paper_order_same_idempotency_request_returns_existing_order(paper_order_runtime):
    factory, service = paper_order_runtime

    first = service.create(_order())
    replay = service.create(_order())

    assert replay.order_id == first.order_id
    assert replay.decision == "ALREADY_CREATED"
    with factory() as session:
        orders = session.scalars(select(PaperOrderModel)).all()
        events = session.scalars(select(PaperOrderEventModel)).all()
        assert len(orders) == 1
        assert len(events) == 1


def test_create_paper_order_rejects_reused_key_with_different_payload(paper_order_runtime):
    _factory, service = paper_order_runtime

    service.create(_order())
    with pytest.raises(PaperOrderIdempotencyConflictError):
        service.create(_order(quantity="0.002"))


def test_create_paper_order_rolls_back_if_failure_occurs_after_order_insert(paper_order_runtime):
    factory, service = paper_order_runtime

    def fail_after_first_flush(_session, _flush_context):
        raise RuntimeError("injected failure after order insert")

    # create() first flushes the order row, then writes its lifecycle and audit
    # event. Failure after that first flush must leave none of those records.
    event.listen(Session, "after_flush", fail_after_first_flush)
    try:
        with pytest.raises(RuntimeError, match="injected failure"):
            service.create(_order(key="paper-create-rollback-0001"))
    finally:
        event.remove(Session, "after_flush", fail_after_first_flush)

    with factory() as session:
        assert session.scalars(select(PaperOrderModel)).all() == []
        assert session.scalars(select(PaperOrderLifecycleModel)).all() == []
        assert session.scalars(select(PaperOrderEventModel)).all() == []


def test_cancel_paper_order_is_idempotent_and_records_one_audit_event(paper_order_runtime):
    factory, service = paper_order_runtime
    created = service.create(_order())
    command = CancelPaperOrder(idempotency_key="cancel-order-0001")

    cancelled = service.cancel(created.order_id, command)
    replay = service.cancel(created.order_id, command)

    assert cancelled.status == "CANCELLED"
    assert cancelled.decision == "CANCELLED"
    assert replay.status == "CANCELLED"
    assert replay.decision == "ALREADY_CANCELLED"
    with factory() as session:
        events = session.scalars(select(PaperOrderEventModel).where(
            PaperOrderEventModel.order_id == str(created.order_id)
        )).all()
        assert [event.action for event in events].count("CANCELLED") == 1
        lifecycle = session.scalar(select(PaperOrderLifecycleModel).where(
            PaperOrderLifecycleModel.order_id == str(created.order_id)
        ))
        execution_event = session.scalar(select(PaperExecutionEventModel).where(
            PaperExecutionEventModel.order_id == str(created.order_id)
        ))
        assert lifecycle.status == "CANCELLED"
        assert lifecycle.version == 2
        assert execution_event.event_type == "CANCELLED"


def test_cancel_paper_order_rejects_reusing_key_for_another_order(paper_order_runtime):
    _factory, service = paper_order_runtime
    first = service.create(_order(key="paper-create-0001"))
    second = service.create(_order(key="paper-create-0002"))

    service.cancel(first.order_id, CancelPaperOrder(idempotency_key="cancel-order-0001"))
    with pytest.raises(PaperOrderIdempotencyConflictError):
        service.cancel(second.order_id, CancelPaperOrder(idempotency_key="cancel-order-0001"))


def test_cancel_paper_order_rolls_back_if_failure_occurs_after_execution_event_insert(paper_order_runtime):
    factory, service = paper_order_runtime
    created = service.create(_order())
    flush_count = 0

    def fail_after_first_flush(_session, _flush_context):
        nonlocal flush_count
        flush_count += 1
        if flush_count == 1:
            raise RuntimeError("injected failure after cancellation execution event")

    # cancel() flushes its execution event before mutating lifecycle/order and
    # inserting the audit event. The exception must roll back that first write.
    event.listen(Session, "after_flush", fail_after_first_flush)
    try:
        with pytest.raises(RuntimeError, match="injected failure"):
            service.cancel(
                created.order_id,
                CancelPaperOrder(idempotency_key="cancel-rollback-injected-0001"),
            )
    finally:
        event.remove(Session, "after_flush", fail_after_first_flush)

    with factory() as session:
        order = session.get(PaperOrderModel, str(created.order_id))
        lifecycle = session.scalar(select(PaperOrderLifecycleModel).where(
            PaperOrderLifecycleModel.order_id == str(created.order_id)
        ))
        execution_events = session.scalars(select(PaperExecutionEventModel).where(
            PaperExecutionEventModel.order_id == str(created.order_id)
        )).all()
        audit_events = session.scalars(select(PaperOrderEventModel).where(
            PaperOrderEventModel.order_id == str(created.order_id)
        )).all()
        assert order.status == "AWAITING_PRICE"
        assert order.cancelled_at is None
        assert lifecycle.status == "AWAITING_PRICE"
        assert lifecycle.version == 1
        assert execution_events == []
        assert [item.action for item in audit_events] == ["CREATED"]


def test_create_idempotent_response_uses_lifecycle_not_legacy_status(paper_order_runtime):
    factory, service = paper_order_runtime
    created = service.create(_order())
    with factory.begin() as session:
        order = session.get(PaperOrderModel, str(created.order_id))
        order.status = "CANCELLED"  # Legacy field is not the lifecycle authority.

    replay = service.create(_order())

    assert replay.status == "AWAITING_PRICE"
    assert replay.decision == "ALREADY_CREATED"


def test_cancel_uses_lifecycle_when_legacy_status_diverges(paper_order_runtime):
    factory, service = paper_order_runtime
    created = service.create(_order())
    with factory.begin() as session:
        order = session.get(PaperOrderModel, str(created.order_id))
        order.status = "CANCELLED"  # Legacy field must not block a valid lifecycle transition.

    result = service.cancel(
        created.order_id, CancelPaperOrder(idempotency_key="cancel-lifecycle-authority-01")
    )

    assert result.status == "CANCELLED"
    assert result.decision == "CANCELLED"
    with factory() as session:
        lifecycle = session.scalar(select(PaperOrderLifecycleModel).where(
            PaperOrderLifecycleModel.order_id == str(created.order_id)
        ))
        assert lifecycle.status == "CANCELLED"
        assert lifecycle.version == 2


def test_create_idempotent_replay_fails_closed_when_lifecycle_is_missing(paper_order_runtime):
    factory, service = paper_order_runtime
    created = service.create(_order())
    with factory.begin() as session:
        lifecycle = session.scalar(select(PaperOrderLifecycleModel).where(
            PaperOrderLifecycleModel.order_id == str(created.order_id)
        ))
        session.delete(lifecycle)

    with pytest.raises(PaperOrderReservationInvariantError, match="proyección de ciclo de vida"):
        service.create(_order())
