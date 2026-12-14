from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import select, func, delete, update
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.db.models import (
    PaperCashReservationModel,
    PaperCashReservationMovementModel,
    PaperExecutionEventModel,
    PaperFillModel,
    PaperAssetMovementModel,
    LedgerEntryModel,
    PaperOrderEvaluationModel,
    PaperOrderEventModel,
    PaperOrderModel,
    PaperTradingRuleModel,
)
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




def test_paper_order_evaluation_history_is_append_only_on_postgresql(postgres_order_context):
    order_id, now, evaluator, _ = postgres_order_context
    result = evaluator.evaluate(
        order_id,
        feed_enabled=True,
        feed_active=True,
        connected=True,
        last_message_at_by_symbol={"BTCUSDT": now},
        now=now,
    )
    evaluation_id = result["evaluation_id"]

    with pytest.raises(ProgrammingError):
        with SessionLocal.begin() as session:
            session.execute(
                update(PaperOrderEvaluationModel)
                .where(PaperOrderEvaluationModel.id == evaluation_id)
                .values(payload={"decision": "FILLED"})
            )

    with pytest.raises(ProgrammingError):
        with SessionLocal.begin() as session:
            session.execute(
                delete(PaperOrderEvaluationModel)
                .where(PaperOrderEvaluationModel.id == evaluation_id)
            )

    with SessionLocal() as session:
        record = session.get(PaperOrderEvaluationModel, evaluation_id)
        assert record is not None
        assert record.payload["decision"] == result["decision"]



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



def test_postgresql_execution_records_are_append_only_and_fill_event_order_is_composite(
    postgres_order_context,
):
    original_order_id, now, _, _ = postgres_order_context
    fill_order_id = str(uuid4())
    second_order_id = str(uuid4())
    event_id = str(uuid4())
    standalone_event_id = str(uuid4())
    fill_id = str(uuid4())
    rule_id = str(uuid4())

    with SessionLocal.begin() as session:
        portfolio_id = session.get(PaperOrderModel, str(original_order_id)).portfolio_id
        for order_id, key in (
            (fill_order_id, "pg-trigger-fill-order"),
            (second_order_id, "pg-trigger-second-order"),
        ):
            session.add(PaperOrderModel(
                id=order_id,
                portfolio_id=portfolio_id,
                symbol="BTCUSDT",
                side="LONG",
                trade_action="BUY",
                order_type="LIMIT",
                quantity=Decimal("0.001"),
                limit_price=Decimal("65000"),
                stop_price=Decimal("64000"),
                status="AWAITING_PRICE",
                idempotency_key=key,
                created_at=now,
            ))
        # Flush parent orders before dependent execution events. The ORM mappings
        # intentionally avoid relationship-driven persistence ordering.
        session.flush()
        session.add(PaperTradingRuleModel(
            id=rule_id,
            symbol="BTCUSDT",
            quote_currency="USDT",
            base_asset="BTC",
            version=1,
            provider="TEST",
            source_reference="test://paper-fill-identity",
            captured_at=now,
            tick_size=Decimal("0.01"),
            min_price=Decimal("0.01"),
            max_price=Decimal("1000000"),
            step_size=Decimal("0.00001"),
            min_quantity=Decimal("0.00001"),
            max_quantity=Decimal("1000"),
            min_notional=Decimal("5"),
            validation_status="VALIDATED",
            status="APPROVED",
            created_at=now,
            approved_at=now,
            approved_by="test-operator",
            approval_reason="PostgreSQL integrity test",
        ))
        session.add(PaperExecutionEventModel(
            id=event_id,
            order_id=fill_order_id,
            event_type="PARTIALLY_FILLED",
            from_status="OPEN",
            to_status="PARTIALLY_FILLED",
            idempotency_key="pg-trigger-event-0001",
            payload={},
            created_at=now,
        ))
        session.add(PaperExecutionEventModel(
            id=standalone_event_id,
            order_id=second_order_id,
            event_type="ORDER_OPENED",
            from_status="AWAITING_PRICE",
            to_status="OPEN",
            idempotency_key="pg-trigger-standalone-event",
            payload={},
            created_at=now,
        ))
        # Persist the approved market rule and matching execution event before
        # inserting the fill: the PostgreSQL identity trigger validates both
        # dependencies with immediate SELECTs, and these mappings have no
        # relationship-driven flush ordering.
        session.flush()
        session.add(PaperFillModel(
            id=fill_id,
            order_id=fill_order_id,
            execution_event_id=event_id,
            source_quote_id=None,
            fill_sequence=1,
            quantity=Decimal("0.001"),
            price=Decimal("65000"),
            quote_quantity=Decimal("65"),
            fee_amount=Decimal("0"),
            fee_currency="USDT",
            symbol="BTCUSDT",
            side="LONG",
            trade_action="BUY",
            base_asset="BTC",
            quote_asset="USDT",
            trading_rule_id=rule_id,
            trading_rule_version=1,
            idempotency_key="pg-trigger-fill-0001",
            executed_at=now,
            created_at=now,
        ))

    # PostgreSQL settlement guards must validate linkage, sign, currency,
    # asset identity and immutability independently of the application service.
    with pytest.raises((IntegrityError, ProgrammingError)):
        with SessionLocal.begin() as session:
            session.add(LedgerEntryModel(
                id=str(uuid4()),
                portfolio_id=portfolio_id,
                order_id=fill_order_id,
                fill_id=fill_id,
                entry_type="DEPOSIT",
                amount=Decimal("65"),
                currency="USDT",
                description="invalid linked deposit",
                idempotency_key="pg-invalid-fill-ledger-type",
                created_at=now,
            ))

    with pytest.raises((IntegrityError, ProgrammingError)):
        with SessionLocal.begin() as session:
            session.add(LedgerEntryModel(
                id=str(uuid4()),
                portfolio_id=portfolio_id,
                order_id=fill_order_id,
                fill_id=fill_id,
                entry_type="PAPER_BUY_SETTLEMENT",
                amount=Decimal("65"),
                currency="USDT",
                description="invalid positive settlement",
                idempotency_key="pg-invalid-fill-ledger-sign",
                created_at=now,
            ))

    with SessionLocal.begin() as session:
        session.add(LedgerEntryModel(
            id=str(uuid4()),
            portfolio_id=portfolio_id,
            order_id=fill_order_id,
            fill_id=fill_id,
            entry_type="PAPER_BUY_SETTLEMENT",
            amount=Decimal("-65"),
            currency="USDT",
            description="PAPER BUY settlement",
            idempotency_key="pg-valid-fill-ledger",
            created_at=now,
        ))

    with pytest.raises((IntegrityError, ProgrammingError)):
        with SessionLocal.begin() as session:
            session.add(PaperAssetMovementModel(
                id=str(uuid4()),
                portfolio_id=portfolio_id,
                order_id=fill_order_id,
                fill_id=fill_id,
                asset="ETH",
                amount=Decimal("0.001"),
                movement_type="FILL_BUY",
                idempotency_key="pg-invalid-fill-asset-name",
                created_at=now,
            ))

    with pytest.raises((IntegrityError, ProgrammingError)):
        with SessionLocal.begin() as session:
            session.add(PaperAssetMovementModel(
                id=str(uuid4()),
                portfolio_id=portfolio_id,
                order_id=fill_order_id,
                fill_id=fill_id,
                asset="BTC",
                amount=Decimal("0.002"),
                movement_type="FILL_BUY",
                idempotency_key="pg-invalid-fill-asset-amount",
                created_at=now,
            ))

    with SessionLocal.begin() as session:
        session.add(PaperAssetMovementModel(
            id=str(uuid4()),
            portfolio_id=portfolio_id,
            order_id=fill_order_id,
            fill_id=fill_id,
            asset="BTC",
            amount=Decimal("0.001"),
            movement_type="FILL_BUY",
            idempotency_key="pg-valid-fill-asset-movement",
            created_at=now,
        ))

    for statement in (
        update(LedgerEntryModel)
        .where(LedgerEntryModel.fill_id == fill_id)
        .values(description="tampered settlement"),
        delete(LedgerEntryModel).where(LedgerEntryModel.fill_id == fill_id),
        update(PaperAssetMovementModel)
        .where(PaperAssetMovementModel.fill_id == fill_id)
        .values(amount=Decimal("0.002")),
        delete(PaperAssetMovementModel).where(PaperAssetMovementModel.fill_id == fill_id),
    ):
        with pytest.raises(ProgrammingError):
            with SessionLocal.begin() as session:
                session.execute(statement)

    # The second order has the same market identity and valid rule, so the
    # rejection specifically proves that the execution event belongs to the
    # same order as the fill.
    with pytest.raises((IntegrityError, ProgrammingError)):
        with SessionLocal.begin() as session:
            session.add(PaperFillModel(
                id=str(uuid4()),
                order_id=second_order_id,
                execution_event_id=event_id,
                source_quote_id=None,
                fill_sequence=1,
                quantity=Decimal("0.001"),
                price=Decimal("65000"),
                quote_quantity=Decimal("65"),
                fee_amount=Decimal("0"),
                fee_currency="USDT",
                symbol="BTCUSDT",
                side="LONG",
                trade_action="BUY",
                base_asset="BTC",
                quote_asset="USDT",
                trading_rule_id=rule_id,
                trading_rule_version=1,
                idempotency_key="pg-trigger-cross-order-fill",
                executed_at=now,
                created_at=now,
            ))

    for statement in (
        update(PaperExecutionEventModel)
        .where(PaperExecutionEventModel.id == standalone_event_id)
        .values(to_status="CANCELLED"),
        delete(PaperExecutionEventModel).where(PaperExecutionEventModel.id == standalone_event_id),
        update(PaperFillModel)
        .where(PaperFillModel.id == fill_id)
        .values(price=Decimal("1")),
        delete(PaperFillModel).where(PaperFillModel.id == fill_id),
    ):
        with pytest.raises((IntegrityError, ProgrammingError)):
            with SessionLocal.begin() as session:
                session.execute(statement)

    with SessionLocal() as session:
        assert session.get(PaperExecutionEventModel, event_id) is not None
        assert session.get(PaperExecutionEventModel, standalone_event_id) is not None
        assert session.get(PaperFillModel, fill_id) is not None


def test_postgresql_asset_trade_action_and_price_filter_guards_reject_mutations(
    postgres_order_context,
):
    order_id, now, _, _ = postgres_order_context
    rule_id = str(uuid4())

    with SessionLocal.begin() as session:
        session.add(PaperTradingRuleModel(
            id=rule_id,
            symbol="ETHUSDT",
            quote_currency="USDT",
            base_asset="ETH",
            version=1,
            provider="TEST",
            source_reference="test://postgres-trigger",
            captured_at=now,
            tick_size=Decimal("0.01"),
            min_price=Decimal("0.01"),
            max_price=Decimal("1000000"),
            step_size=Decimal("0.001"),
            min_quantity=Decimal("0.001"),
            max_quantity=Decimal("10"),
            min_notional=Decimal("5"),
            validation_status="VALIDATED",
            status="DRAFT",
            created_at=now,
        ))

    invalid_mutations = (
        update(PaperTradingRuleModel)
        .where(PaperTradingRuleModel.id == rule_id)
        .values(base_asset="WRONG"),
        update(PaperTradingRuleModel)
        .where(PaperTradingRuleModel.id == rule_id)
        .values(min_price=Decimal("0.02")),
        update(PaperOrderModel)
        .where(PaperOrderModel.id == str(order_id))
        .values(trade_action="SELL"),
    )
    for statement in invalid_mutations:
        with pytest.raises((IntegrityError, ProgrammingError)):
            with SessionLocal.begin() as session:
                session.execute(statement)

    with SessionLocal() as session:
        rule = session.get(PaperTradingRuleModel, rule_id)
        order = session.get(PaperOrderModel, str(order_id))
        assert rule.base_asset == "ETH"
        assert rule.min_price == Decimal("0.01000000")
        assert order.trade_action == "BUY"


def test_postgresql_reservation_movement_event_reference_is_order_scoped(
    postgres_order_context,
):
    order_id, now, _, order_service = postgres_order_context
    second_order = order_service.create(CreatePaperOrderRequest(
        symbol="ETHUSDT",
        side="LONG",
        trade_action="BUY",
        order_type="MARKET",
        quantity=Decimal("0.01"),
        stop_price=Decimal("3000"),
        idempotency_key="pg-trigger-reservation-second-order",
    ))
    event_id = str(uuid4())
    reservation_id = str(uuid4())

    with SessionLocal.begin() as session:
        session.add(PaperExecutionEventModel(
            id=event_id,
            order_id=str(second_order.order_id),
            event_type="ORDER_OPENED",
            from_status="AWAITING_PRICE",
            to_status="OPEN",
            idempotency_key="pg-trigger-reservation-event",
            payload={},
            created_at=now,
        ))
        session.add(PaperCashReservationModel(
            id=reservation_id,
            portfolio_id=str(session.scalar(select(PaperOrderModel.portfolio_id).where(
                PaperOrderModel.id == str(order_id)
            ))),
            order_id=str(order_id),
            amount=Decimal("10"),
            currency="USDT",
            status="ACTIVE",
            idempotency_key="pg-trigger-reservation",
            created_at=now,
            resolved_at=None,
        ))

    # A valid initial movement can be written, but the append-only trigger
    # must reject both mutation and deletion.
    reserved_movement_id = str(uuid4())
    with SessionLocal.begin() as session:
        session.add(PaperCashReservationMovementModel(
            id=reserved_movement_id,
            reservation_id=reservation_id,
            order_id=str(order_id),
            movement_sequence=1,
            movement_type="RESERVED",
            amount=Decimal("10"),
            currency="USDT",
            fill_id=None,
            execution_event_id=None,
            idempotency_key="pg-trigger-reserved-movement",
            reason="Initial reservation movement for trigger test.",
            created_at=now,
        ))

    for statement in (
        update(PaperCashReservationMovementModel)
        .where(PaperCashReservationMovementModel.id == reserved_movement_id)
        .values(reason="mutated"),
        delete(PaperCashReservationMovementModel)
        .where(PaperCashReservationMovementModel.id == reserved_movement_id),
    ):
        with pytest.raises((IntegrityError, ProgrammingError)):
            with SessionLocal.begin() as session:
                session.execute(statement)

    # The event exists, but belongs to a different order than this reservation.
    with pytest.raises((IntegrityError, ProgrammingError)):
        with SessionLocal.begin() as session:
            session.add(PaperCashReservationMovementModel(
                id=str(uuid4()),
                reservation_id=reservation_id,
                order_id=str(order_id),
                movement_sequence=2,
                movement_type="RELEASED",
                amount=Decimal("1"),
                currency="USDT",
                fill_id=None,
                execution_event_id=event_id,
                idempotency_key="pg-trigger-cross-order-release",
                reason="Negative test: cross-order event must be rejected.",
                created_at=now,
            ))

    with SessionLocal() as session:
        assert session.get(PaperCashReservationModel, reservation_id) is not None
        assert session.scalar(
            select(func.count()).select_from(PaperCashReservationMovementModel)
            .where(PaperCashReservationMovementModel.reservation_id == reservation_id)
        ) == 1
