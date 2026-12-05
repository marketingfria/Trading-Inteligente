from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.models import (
    LedgerEntryModel,
    PaperOrderEvaluationModel,
    PaperOrderModel,
    PaperPositionModel,
    PortfolioModel,
)
from app.services.market_data_service import MarketDataService
from app.services.paper_order_evaluation_service import PaperOrderEvaluationService


@pytest.fixture
def evaluation_context():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    portfolio_id = str(uuid4())
    order_id = str(uuid4())
    now = datetime(2026, 12, 5, 3, 0, tzinfo=timezone.utc)
    with factory.begin() as session:
        session.add(PortfolioModel(
            id=portfolio_id, singleton_key=1, currency="USDT",
            initial_balance=Decimal("1000"), created_at=now,
        ))
        session.add(PaperOrderModel(
            id=order_id, portfolio_id=portfolio_id, symbol="BTCUSDT",
            side="LONG", order_type="MARKET", quantity=Decimal("0.001"),
            limit_price=None, stop_price=Decimal("64000"),
            status="AWAITING_PRICE", idempotency_key="order-key-0001",
            created_at=now,
        ))
    market = MarketDataService(factory)
    service = PaperOrderEvaluationService(market, factory)
    yield engine, factory, market, service, order_id, now
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def add_quote(market, now, *, bid="65000", ask="65001"):
    market.ingest_binance_ticker({
        "e": "24hrTicker",
        "E": int(now.timestamp() * 1000),
        "s": "BTCUSDT",
        "b": bid,
        "a": ask,
        "c": "65000.5",
    }, received_at=now)


def test_market_long_uses_ask_and_is_blocked_without_approved_policy(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now)
    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True, last_message_at=now, now=now
    )
    assert result["decision"] == "BLOCKED_RISK_POLICY"
    assert result["reference_price"] == "65001.00000000"
    assert result["risk_policy"] == "NOT_APPROVED"
    assert result["execution_authorized"] is False
    assert result["fills_created"] is False
    assert result["positions_changed"] is False
    assert result["ledger_changed"] is False
    with factory() as session:
        order = session.get(PaperOrderModel, order_id)
        assert order.status == "AWAITING_PRICE"
        assert session.scalar(select(func.count()).select_from(PaperPositionModel)) == 0
        assert session.scalar(select(func.count()).select_from(LedgerEntryModel)) == 0


def test_short_uses_bid_and_short_limit_is_not_met(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now, bid="100", ask="101")
    with factory.begin() as session:
        order = session.get(PaperOrderModel, order_id)
        order.side = "SHORT"
        order.order_type = "LIMIT"
        order.limit_price = Decimal("101")
        order.stop_price = Decimal("102")
    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True, last_message_at=now, now=now
    )
    assert result["decision"] == "LIMIT_NOT_MET"
    assert result["reference_price"] == "100.00000000"


def test_limit_long_met_is_still_blocked_by_risk_policy(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now, bid="99", ask="100")
    with factory.begin() as session:
        order = session.get(PaperOrderModel, order_id)
        order.order_type = "LIMIT"
        order.limit_price = Decimal("100")
    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True, last_message_at=now, now=now
    )
    assert result["decision"] == "BLOCKED_RISK_POLICY"
    assert result["reference_price"] == "100.00000000"


@pytest.mark.parametrize(
    ("enabled", "active", "connected", "expected"),
    [
        (False, False, False, "WAITING_FOR_FEED"),
        (True, False, False, "WAITING_FOR_FEED"),
        (True, True, False, "WAITING_FOR_FEED"),
        (True, True, True, "WAITING_FOR_PRICE"),
    ],
)
def test_feed_or_price_unavailable_fails_closed(
    evaluation_context, enabled, active, connected, expected
):
    engine, factory, market, service, order_id, now = evaluation_context
    result = service.evaluate(
        order_id,
        feed_enabled=enabled,
        feed_active=active,
        connected=connected,
        last_message_at=now,
        now=now,
    )
    assert result["decision"] == expected
    assert result["execution_authorized"] is False


def test_connected_feed_without_message_fails_closed_even_with_recent_quote(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now)
    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True, now=now
    )
    assert result["decision"] == "WAITING_FOR_FEED"
    assert result["market_symbol_health"] == "UNAVAILABLE"
    assert result["execution_authorized"] is False


def test_stale_feed_message_fails_closed_even_with_recent_quote(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now)
    result = service.evaluate(
        order_id,
        feed_enabled=True,
        feed_active=True,
        connected=True,
        last_message_at=now - timedelta(seconds=11),
        now=now,
    )
    assert result["decision"] == "WAITING_FOR_FEED"
    assert result["execution_authorized"] is False


def test_future_feed_message_outside_tolerance_fails_closed(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now)
    result = service.evaluate(
        order_id,
        feed_enabled=True,
        feed_active=True,
        connected=True,
        last_message_at=now + timedelta(seconds=3),
        now=now,
    )
    assert result["decision"] == "WAITING_FOR_FEED"
    assert result["execution_authorized"] is False


def test_same_order_and_quote_event_is_idempotent(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now)
    first = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True, last_message_at=now, now=now
    )
    second = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True, last_message_at=now, now=now
    )
    assert first["evaluation_id"] == second["evaluation_id"]
    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(PaperOrderEvaluationModel)
        ) == 1


def test_cancelled_order_is_recorded_without_market_evaluation(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    with factory.begin() as session:
        session.get(PaperOrderModel, order_id).status = "CANCELLED"
    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True, last_message_at=now, now=now
    )
    assert result["decision"] == "CANCELLED"
    assert result["execution_authorized"] is False
