from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from threading import Barrier

import pytest
from sqlalchemy import select, func, delete
from sqlalchemy.exc import IntegrityError

from app.db.models import PaperOrderEvaluationModel, PaperOrderEventModel, PaperOrderModel
from app.db.session import engine, SessionLocal
from app.schemas.orders import CreatePaperOrderRequest, CancelPaperOrderRequest
from app.schemas.portfolio import CreatePortfolioRequest
from app.services.market_data_service import MarketDataService
from app.services.paper_order_evaluation_service import PaperOrderEvaluationService
from app.services.paper_order_service import PaperOrderService
from app.services.portfolio_service import PortfolioService


pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql",
    reason="Esta prueba valida bloqueos de fila reales de PostgreSQL.",
)


@pytest.fixture
def postgres_order_context():
    portfolio_service = PortfolioService(SessionLocal)
    portfolio_service.reset_for_tests()
    portfolio_service.create(CreatePortfolioRequest(initial_balance=Decimal("1000")))
    order_service = PaperOrderService(SessionLocal)
    order = order_service.create(CreatePaperOrderRequest(
        symbol="BTCUSDT",
        side="LONG",
        trade_action="BUY",
        order_type="MARKET",
        quantity=Decimal("0.001"),
        stop_price=Decimal("64000"),
        idempotency_key="pg-race-order-0001",
    ))
    now = datetime.now(timezone.utc)
    market = MarketDataService(SessionLocal)
    market.ingest_binance_ticker({
        "e": "24hrTicker",
        "E": int(now.timestamp() * 1000),
        "s": "BTCUSDT",
        "b": "65000",
        "a": "65001",
        "c": "65000.5",
    }, received_at=now)
    evaluator = PaperOrderEvaluationService(market, SessionLocal)
    yield order.order_id, now, evaluator, order_service
    portfolio_service.reset_for_tests()


def test_evaluation_and_cancellation_serialize_on_postgresql(postgres_order_context):
    order_id, now, evaluator, order_service = postgres_order_context
    barrier = Barrier(2)

    def evaluate():
        barrier.wait(timeout=10)
        return evaluator.evaluate(
            order_id,
            feed_enabled=True,
            feed_active=True,
            connected=True,
            last_message_at_by_symbol={"BTCUSDT": now},
            now=now,
        )

    def cancel():
        barrier.wait(timeout=10)
        return order_service.cancel(
            order_id, CancelPaperOrderRequest(idempotency_key="pg-cancel-race-0001")
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        evaluation_future = pool.submit(evaluate)
        cancellation_future = pool.submit(cancel)
        evaluation = evaluation_future.result(timeout=30)
        cancellation = cancellation_future.result(timeout=30)

    assert cancellation.status == "CANCELLED"
    assert evaluation["decision"] in {"BLOCKED_RISK_POLICY", "CANCELLED"}
    with SessionLocal() as session:
        order = session.get(PaperOrderModel, str(order_id))
        assert order.status == "CANCELLED"
        assert session.scalar(
            select(func.count()).select_from(PaperOrderEvaluationModel)
            .where(PaperOrderEvaluationModel.order_id == str(order_id))
        ) == 1


def test_evaluation_audit_prevents_order_deletion_on_postgresql(postgres_order_context):
    order_id, now, evaluator, _ = postgres_order_context
    evaluator.evaluate(
        order_id,
        feed_enabled=True,
        feed_active=True,
        connected=True,
        last_message_at_by_symbol={"BTCUSDT": now},
        now=now,
    )
    with pytest.raises(IntegrityError):
        with SessionLocal.begin() as session:
            session.execute(delete(PaperOrderEventModel).where(PaperOrderEventModel.order_id == str(order_id)))
            session.delete(session.get(PaperOrderModel, str(order_id)))
    with SessionLocal() as session:
        assert session.get(PaperOrderModel, str(order_id)) is not None
        assert session.scalar(
            select(func.count()).select_from(PaperOrderEvaluationModel)
            .where(PaperOrderEvaluationModel.order_id == str(order_id))
        ) == 1



def test_concurrent_same_quote_evaluation_is_idempotent_on_postgresql(postgres_order_context):
    order_id, now, evaluator, _ = postgres_order_context
    barrier = Barrier(2)

    def evaluate():
        barrier.wait(timeout=10)
        return evaluator.evaluate(
            order_id,
            feed_enabled=True,
            feed_active=True,
            connected=True,
            last_message_at_by_symbol={"BTCUSDT": now},
            now=now,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_future = pool.submit(evaluate)
        second_future = pool.submit(evaluate)
        first = first_future.result(timeout=30)
        second = second_future.result(timeout=30)

    assert first["evaluation_id"] == second["evaluation_id"]
    with SessionLocal() as session:
        assert session.scalar(
            select(func.count()).select_from(PaperOrderEvaluationModel)
            .where(PaperOrderEvaluationModel.order_id == str(order_id))
        ) == 1

def test_order_event_without_evaluation_prevents_order_deletion_on_postgresql(
    postgres_order_context,
):
    order_id, _, _, _ = postgres_order_context

    with SessionLocal() as session:
        assert session.scalar(
            select(func.count()).select_from(PaperOrderEvaluationModel)
            .where(PaperOrderEvaluationModel.order_id == str(order_id))
        ) == 0
        event_count = session.scalar(
            select(func.count()).select_from(PaperOrderEventModel)
            .where(PaperOrderEventModel.order_id == str(order_id))
        )
        assert event_count >= 1

    with pytest.raises(IntegrityError):
        with SessionLocal.begin() as session:
            session.delete(session.get(PaperOrderModel, str(order_id)))

    with SessionLocal() as session:
        assert session.get(PaperOrderModel, str(order_id)) is not None
        assert session.scalar(
            select(func.count()).select_from(PaperOrderEventModel)
            .where(PaperOrderEventModel.order_id == str(order_id))
        ) == event_count
