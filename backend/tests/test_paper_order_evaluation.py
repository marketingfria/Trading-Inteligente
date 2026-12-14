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
    PaperOrderLifecycleModel,
    PaperOrderModel,
    PaperPositionModel,
    PortfolioModel,
)
from app.services.market_data_service import MarketDataService
from app.services.paper_order_evaluation_service import (
    EvaluationOrderLifecycleMissingError,
    PaperOrderEvaluationService,
)


def test_evaluation_service_requires_explicit_session_factory():
    market = None
    with pytest.raises(TypeError):
        PaperOrderEvaluationService(market)

    with pytest.raises(ValueError, match="fábrica de sesiones"):
        PaperOrderEvaluationService(market, None)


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
            side="LONG", trade_action="BUY", order_type="MARKET", quantity=Decimal("0.001"),
            limit_price=None, stop_price=Decimal("64000"),
            status="AWAITING_PRICE", idempotency_key="order-key-0001",
            created_at=now,
        ))
        session.add(PaperOrderLifecycleModel(
            id=str(uuid4()), order_id=order_id, status="AWAITING_PRICE",
            version=1, updated_at=now,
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
        order_id, feed_enabled=True, feed_active=True, connected=True, last_message_at_by_symbol={"BTCUSDT": now}, now=now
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


def test_short_is_blocked_and_never_uses_bid(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now, bid="100", ask="101")
    with factory.begin() as session:
        order = session.get(PaperOrderModel, order_id)
        order.side = "SHORT"
        order.order_type = "LIMIT"
        order.limit_price = Decimal("101")
        order.stop_price = Decimal("102")
    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True, last_message_at_by_symbol={"BTCUSDT": now}, now=now
    )
    assert result["decision"] == "BLOCKED_RISK_POLICY"
    assert "SHORT" in result["reason"]
    assert result["reference_price"] is None


def test_legacy_order_without_trade_action_is_blocked_without_market_price(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now)
    with factory.begin() as session:
        session.get(PaperOrderModel, order_id).trade_action = None
    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True,
        last_message_at_by_symbol={"BTCUSDT": now}, now=now,
    )
    assert result["decision"] == "BLOCKED_RISK_POLICY"
    assert "TRADE_ACTION_UNRESOLVED" in result["reason"]
    assert result["reference_price"] is None
    assert result["execution_authorized"] is False


def test_sell_order_is_blocked_and_never_uses_bid(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now, bid="99", ask="100")
    with factory.begin() as session:
        order = session.get(PaperOrderModel, order_id)
        order.trade_action = "SELL"
    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True,
        last_message_at_by_symbol={"BTCUSDT": now}, now=now,
    )
    assert result["decision"] == "BLOCKED_RISK_POLICY"
    assert "SELL" in result["reason"]
    assert result["reference_price"] is None
    assert result["execution_authorized"] is False


def test_limit_long_met_is_still_blocked_by_risk_policy(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now, bid="99", ask="100")
    with factory.begin() as session:
        order = session.get(PaperOrderModel, order_id)
        order.order_type = "LIMIT"
        order.limit_price = Decimal("100")
    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True, last_message_at_by_symbol={"BTCUSDT": now}, now=now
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
        last_message_at_by_symbol={"BTCUSDT": now},
        now=now,
    )
    assert result["decision"] == expected
    assert result["execution_authorized"] is False


def test_other_symbol_message_cannot_freshen_order_symbol(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now)
    result = service.evaluate(
        order_id,
        feed_enabled=True,
        feed_active=True,
        connected=True,
        last_message_at_by_symbol={"ETHUSDT": now},
        now=now,
    )
    assert result["decision"] == "WAITING_FOR_FEED"
    assert result["feed_last_message_at"] is None
    assert result["execution_authorized"] is False


def test_connected_feed_without_message_fails_closed_even_with_recent_quote(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now)
    result = service.evaluate(
        order_id,
        feed_enabled=True,
        feed_active=True,
        connected=True,
        last_message_at_by_symbol={},
        now=now,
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
        last_message_at_by_symbol={"BTCUSDT": now - timedelta(seconds=11)},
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
        last_message_at_by_symbol={"BTCUSDT": now + timedelta(seconds=3)},
        now=now,
    )
    assert result["decision"] == "WAITING_FOR_FEED"
    assert result["execution_authorized"] is False


def test_same_order_and_quote_event_is_idempotent(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now)
    first = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True, last_message_at_by_symbol={"BTCUSDT": now}, now=now
    )
    second = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True, last_message_at_by_symbol={"BTCUSDT": now}, now=now
    )
    assert first["evaluation_id"] == second["evaluation_id"]
    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(PaperOrderEvaluationModel)
        ) == 1


def test_changed_feed_freshness_snapshot_creates_distinct_evaluation(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now)

    first = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True,
        last_message_at_by_symbol={"BTCUSDT": now}, now=now,
    )
    second_feed_message = now + timedelta(seconds=1)
    second = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True,
        last_message_at_by_symbol={"BTCUSDT": second_feed_message}, now=now,
    )

    assert first["decision"] == second["decision"] == "BLOCKED_RISK_POLICY"
    assert first["evaluation_id"] != second["evaluation_id"]
    assert first["feed_last_message_at"] == now.isoformat()
    assert second["feed_last_message_at"] == second_feed_message.isoformat()
    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(PaperOrderEvaluationModel)
        ) == 2


def test_changed_order_snapshot_creates_distinct_evaluation(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    add_quote(market, now, bid="99", ask="100")

    with factory.begin() as session:
        order = session.get(PaperOrderModel, order_id)
        order.order_type = "LIMIT"
        order.limit_price = Decimal("101")
        order.quantity = Decimal("0.001")
        order.stop_price = Decimal("64000")

    first = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True,
        last_message_at_by_symbol={"BTCUSDT": now}, now=now,
    )

    with factory.begin() as session:
        order = session.get(PaperOrderModel, order_id)
        order.limit_price = Decimal("102")
        order.quantity = Decimal("0.002")
        order.stop_price = Decimal("63000")

    second = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True,
        last_message_at_by_symbol={"BTCUSDT": now}, now=now,
    )

    assert first["evaluation_id"] != second["evaluation_id"]
    assert first["limit_price"] == "101.00000000"
    assert first["quantity"] == "0.00100000"
    assert first["stop_price"] == "64000.00000000"
    assert second["limit_price"] == "102.00000000"
    assert second["quantity"] == "0.00200000"
    assert second["stop_price"] == "63000.00000000"
    assert second["last_price"] == "65000.50000000"
    assert second["quote_received_at"] == now.isoformat()
    assert second["feed_state"] == {
        "enabled": True, "active": True, "connected": True,
    }
    with factory() as session:
        assert session.scalar(
            select(func.count()).select_from(PaperOrderEvaluationModel)
        ) == 2


def test_cancelled_order_is_recorded_without_market_evaluation(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    with factory.begin() as session:
        session.scalar(select(PaperOrderLifecycleModel).where(PaperOrderLifecycleModel.order_id == order_id)).status = "CANCELLED"
        session.get(PaperOrderModel, order_id).status = "AWAITING_PRICE"
    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True, last_message_at_by_symbol={"BTCUSDT": now}, now=now
    )
    assert result["decision"] == "CANCELLED"
    assert result["execution_authorized"] is False



def test_evaluation_ignores_legacy_cancelled_status_when_lifecycle_is_active(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    with factory.begin() as session:
        session.get(PaperOrderModel, order_id).status = "CANCELLED"
        session.scalar(select(PaperOrderLifecycleModel).where(PaperOrderLifecycleModel.order_id == order_id)).status = "AWAITING_PRICE"
    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True,
        last_message_at_by_symbol={"BTCUSDT": now}, now=now,
    )
    assert result["decision"] != "CANCELLED"


def test_evaluation_fails_closed_when_lifecycle_is_missing(evaluation_context):
    engine, factory, market, service, order_id, now = evaluation_context
    with factory.begin() as session:
        lifecycle = session.scalar(
            select(PaperOrderLifecycleModel).where(
                PaperOrderLifecycleModel.order_id == order_id
            )
        )
        session.delete(lifecycle)
    with pytest.raises(EvaluationOrderLifecycleMissingError):
        service.evaluate(
            order_id, feed_enabled=True, feed_active=True, connected=True,
            last_message_at_by_symbol={"BTCUSDT": now}, now=now,
        )

def _add_approved_percent_price_rule(factory, now, *, up="1.1", down="0.9", interval=0):
    from app.db.models import PaperTradingRuleModel

    rule_id = str(uuid4())
    with factory.begin() as session:
        session.add(PaperTradingRuleModel(
            id=rule_id,
            symbol="BTCUSDT",
            quote_currency="USDT",
            version=1,
            provider="BINANCE",
            source_reference="https://data-api.binance.vision",
            captured_at=now,
            tick_size=Decimal("0.01"),
            step_size=Decimal("0.00001"),
            min_quantity=Decimal("0.00001"),
            max_quantity=Decimal("100"),
            min_notional=Decimal("5"),
            percent_price_multiplier_up=Decimal(up),
            percent_price_multiplier_down=Decimal(down),
            percent_price_avg_price_mins=interval,
            validation_status="VALIDATED",
            status="APPROVED",
            created_at=now,
            approved_at=now,
            approved_by="test-operator",
            approval_reason="Automated test fixture",
        ))
    return rule_id


class _FixedPercentPriceSelector:
    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.calls = []

    def get_reference(self, symbol, *, avg_price_mins):
        self.calls.append((symbol, avg_price_mins))
        return self.snapshot


def _percent_reference(now, *, price="100", interval=0):
    from app.services.percent_price_reference_selector import PercentPriceReferenceSnapshot

    return PercentPriceReferenceSnapshot(
        symbol="BTCUSDT",
        price=Decimal(price),
        source="BINANCE_LAST_TRADE" if interval == 0 else "BINANCE_AVERAGE_PRICE",
        interval_minutes=interval,
        source_timestamp=now,
        received_at=now,
        metadata={"test": True},
    )


def test_limit_evaluation_records_accepted_percent_price_evidence(evaluation_context):
    engine, factory, market, _service, order_id, now = evaluation_context
    add_quote(market, now, bid="99", ask="100")
    with factory.begin() as session:
        order = session.get(PaperOrderModel, order_id)
        order.order_type = "LIMIT"
        order.limit_price = Decimal("100")
    _add_approved_percent_price_rule(factory, now)
    selector = _FixedPercentPriceSelector(_percent_reference(now))
    service = PaperOrderEvaluationService(
        market, factory, percent_price_selector=selector
    )

    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True,
        last_message_at_by_symbol={"BTCUSDT": now}, now=now,
    )

    assert result["decision"] == "BLOCKED_RISK_POLICY"
    assert result["percent_price"]["applicable"] is True
    assert result["percent_price"]["accepted"] is True
    assert result["percent_price"]["lower_bound"] == "90.00000000"
    assert result["percent_price"]["upper_bound"] == "110.00000000"
    assert result["percent_price"]["source"] == "BINANCE_LAST_TRADE"
    assert selector.calls == [("BTCUSDT", 0)]
    assert result["execution_authorized"] is False
    assert result["fills_created"] is False
    assert result["positions_changed"] is False
    assert result["ledger_changed"] is False


def test_limit_evaluation_blocks_percent_price_outside_dynamic_bounds(evaluation_context):
    engine, factory, market, _service, order_id, now = evaluation_context
    add_quote(market, now, bid="99", ask="100")
    with factory.begin() as session:
        order = session.get(PaperOrderModel, order_id)
        order.order_type = "LIMIT"
        order.limit_price = Decimal("120")
    _add_approved_percent_price_rule(factory, now)
    selector = _FixedPercentPriceSelector(_percent_reference(now))
    service = PaperOrderEvaluationService(
        market, factory, percent_price_selector=selector
    )

    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True,
        last_message_at_by_symbol={"BTCUSDT": now}, now=now,
    )

    assert result["decision"] == "BLOCKED_RISK_POLICY"
    assert result["percent_price"]["accepted"] is False
    assert result["percent_price"]["reason"] == "OUTSIDE_PERCENT_PRICE"
    assert result["percent_price"]["lower_bound"] == "90.00000000"
    assert result["percent_price"]["upper_bound"] == "110.00000000"
    assert result["execution_authorized"] is False


def test_limit_evaluation_fails_closed_when_percent_price_reference_is_unavailable(evaluation_context):
    engine, factory, market, _service, order_id, now = evaluation_context
    add_quote(market, now, bid="99", ask="100")
    with factory.begin() as session:
        order = session.get(PaperOrderModel, order_id)
        order.order_type = "LIMIT"
        order.limit_price = Decimal("100")
    _add_approved_percent_price_rule(factory, now)

    class FailingSelector:
        def get_reference(self, symbol, *, avg_price_mins):
            raise RuntimeError("provider unavailable")

    service = PaperOrderEvaluationService(
        market, factory, percent_price_selector=FailingSelector()
    )
    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True,
        last_message_at_by_symbol={"BTCUSDT": now}, now=now,
    )

    assert result["decision"] == "BLOCKED_RISK_POLICY"
    assert result["percent_price"]["accepted"] is False
    assert result["percent_price"]["reason"] == "PERCENT_PRICE_REFERENCE_UNAVAILABLE"
    assert result["execution_authorized"] is False

def test_newly_approved_percent_price_rule_during_evaluation_fails_closed(evaluation_context):
    engine, factory, market, _service, order_id, now = evaluation_context
    add_quote(market, now, bid="99", ask="100")
    with factory.begin() as session:
        order = session.get(PaperOrderModel, order_id)
        order.order_type = "LIMIT"
        order.limit_price = Decimal("100")

    class RuleAppearingFactory:
        """Inject a newly approved rule between snapshot read and locked phase."""

        def __init__(self, wrapped):
            self.wrapped = wrapped
            self.inserted = False

        def __call__(self, *args, **kwargs):
            return self.wrapped(*args, **kwargs)

        def begin(self, *args, **kwargs):
            if not self.inserted:
                _add_approved_percent_price_rule(self.wrapped, now)
                self.inserted = True
            return self.wrapped.begin(*args, **kwargs)

    injected_factory = RuleAppearingFactory(factory)
    service = PaperOrderEvaluationService(market, injected_factory)

    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True,
        last_message_at_by_symbol={"BTCUSDT": now}, now=now,
    )

    assert result["decision"] == "BLOCKED_RISK_POLICY"
    assert result["percent_price"]["applicable"] is True
    assert result["percent_price"]["accepted"] is False
    assert result["percent_price"]["reason"] == "RULE_CHANGED_DURING_EVALUATION"
    assert result["percent_price"]["rule_changed_during_evaluation"] is True
    assert result["execution_authorized"] is False
    assert result["fills_created"] is False
    assert result["positions_changed"] is False
    assert result["ledger_changed"] is False



def test_slow_percent_reference_lookup_rechecks_feed_at_decision_time(
    evaluation_context, monkeypatch
):
    import app.services.paper_order_evaluation_service as evaluation_module

    engine, factory, market, _service, order_id, now = evaluation_context
    add_quote(market, now)
    _add_approved_percent_price_rule(factory, now)
    selector = _FixedPercentPriceSelector(_percent_reference(now))

    class AdvancingDateTime(datetime):
        calls = 0

        @classmethod
        def now(cls, tz=None):
            cls.calls += 1
            value = now if cls.calls == 1 else now + timedelta(seconds=11)
            return value if tz is None else value.astimezone(tz)

    monkeypatch.setattr(evaluation_module, "datetime", AdvancingDateTime)
    service = PaperOrderEvaluationService(
        market, factory, percent_price_selector=selector
    )

    result = service.evaluate(
        order_id, feed_enabled=True, feed_active=True, connected=True,
        last_message_at_by_symbol={"BTCUSDT": now},
    )

    assert result["decision"] == "WAITING_FOR_FEED"
    assert result["evaluated_at"] == (now + timedelta(seconds=11)).isoformat()
    assert result["execution_authorized"] is False
    assert result["fills_created"] is False
    assert result["positions_changed"] is False
    assert result["ledger_changed"] is False
