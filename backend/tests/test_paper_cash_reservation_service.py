from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, select, func, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import (
    LedgerEntryModel,
    PaperCashReservationModel,
    PaperCashReservationMovementModel,
    PaperCashReservationStateModel,
    PaperExecutionEventModel,
    PaperOrderEventModel,
    PaperOrderLifecycleModel,
    PaperOrderModel,
    PaperTradingRuleModel,
    PortfolioModel,
)
from app.db.session import DATABASE_URL, create_database_runtime
from app.schemas.orders import CancelPaperOrderRequest
from app.services.paper_cash_estimate_service import (
    CostPolicyNotApprovedError,
    UnsupportedCashEstimateOrderError,
)
from app.services.paper_cash_reservation_service import (
    CashReservationAlreadyExistsError,
    CashReservationPercentPriceError,
    CashReservationIdempotencyConflictError,
    CashReservationInsufficientCashError,
    CashReservationLedgerInvariantError,
    CashReservationOrderStateError,
    CashReservationTradingRuleNotApprovedError,
    CashReservationTradingRuleStaleError,
    CashReservationTradingRuleValidationError,
    PaperCashReservationService,
)
from app.services.paper_cost_policy_approval_service import PaperCostPolicyApprovalService
from app.services.paper_order_service import (
    PaperOrderIdempotencyConflictError,
    PaperOrderService,
)
from app.services.paper_trading_rule_approval_service import PaperTradingRuleApprovalService
from app.services.portfolio_service import PortfolioService


class _ReservationContext:
    def __init__(self, portfolio_id, order_id, symbol, policy_id, rule_id, session_factory):
        self.portfolio_id = portfolio_id
        self.order_id = order_id
        self.symbol = symbol
        self.policy_id = policy_id
        self.rule_id = rule_id
        self.session_factory = session_factory

    def __iter__(self):
        return iter((self.portfolio_id, self.order_id, self.symbol, self.policy_id, self.rule_id))


@pytest.fixture
def reservation_context(tmp_path):
    admin_engine = None
    schema = None
    if DATABASE_URL.startswith("postgresql"):
        admin_engine = create_engine(DATABASE_URL, pool_pre_ping=True)
        schema = f"test_reservation_{uuid4().hex}"
        with admin_engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        database_url = DATABASE_URL
    else:
        database_url = f"sqlite:///{tmp_path / 'paper-cash-reservation-service.sqlite3'}"

    runtime = create_database_runtime(database_url)
    if schema is not None:
        def _set_test_search_path(dbapi_connection, *_connection_info):
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute(f'SET search_path TO "{schema}"')
            finally:
                cursor.close()

        # Set the isolated schema whenever a pooled connection is checked out;
        # this also covers connections opened by worker threads in race tests.
        event.listen(runtime.engine, "connect", _set_test_search_path)
        event.listen(runtime.engine, "checkout", _set_test_search_path)

    try:
        if schema is not None:
            # Run the real migration chain so PostgreSQL functions and triggers
            # are present exactly as they are in the deployed database.
            config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            config.set_main_option(
                "script_location",
                str(Path(__file__).resolve().parents[1] / "alembic"),
            )
            with runtime.engine.begin() as connection:
                config.attributes["connection"] = connection
                config.attributes["version_table_schema"] = schema
                command.upgrade(config, "head")
        else:
            Base.metadata.create_all(bind=runtime.engine)

        portfolio_id = str(uuid4())
        now = datetime.now(timezone.utc)
        symbol = f"BTC{uuid4().hex[:8].upper()}USDT"
        with runtime.session_factory.begin() as session:
            portfolio = PortfolioModel(
                id=portfolio_id, singleton_key=1, currency="USDT",
                initial_balance=Decimal("1000"), created_at=now,
            )
            session.add(portfolio)
            session.flush()
            session.add(LedgerEntryModel(
                id=str(uuid4()), portfolio_id=portfolio_id,
                entry_type="INITIAL_DEPOSIT", amount=Decimal("1000"),
                currency="USDT", description="Initial test capital",
                idempotency_key=f"reservation-test-initial-{uuid4()}", created_at=now,
            ))
            order = PaperOrderModel(
                id=str(uuid4()), portfolio_id=portfolio_id, symbol=symbol,
                side="LONG", trade_action="BUY", order_type="LIMIT", quantity=Decimal("0.1"),
                limit_price=Decimal("100"), stop_price=Decimal("95"),
                status="AWAITING_PRICE", idempotency_key=f"reservation-order-{uuid4()}",
                created_at=now,
            )
            session.add(order)
            session.flush()
            session.add(PaperOrderLifecycleModel(
                id=str(uuid4()), order_id=order.id,
                status="AWAITING_PRICE", version=1, updated_at=now,
            ))
            order_id = order.id

        policy_service = PaperCostPolicyApprovalService(runtime.session_factory)
        draft = policy_service.create_draft(
            symbol=symbol, quote_currency="USDT", fee_rate=Decimal("0.001"),
            slippage_buffer_rate=Decimal("0.002"),
        )
        approved = policy_service.approve(
            draft.id, approved_by="reservation-test-operator",
            approval_reason="Test-only policy to validate reservation accounting.",
        )
        rule_service = PaperTradingRuleApprovalService(runtime.session_factory)
        rule_draft = rule_service.create_draft(
            symbol=symbol, quote_currency="USDT", base_asset=symbol[:-4],
            provider="TEST_FIXTURE",
            source_reference="https://example.invalid/market-rule-fixture",
            captured_at=now, tick_size=Decimal("0.01"), min_price=Decimal("0.01"), max_price=Decimal("1000000"), step_size=Decimal("0.001"),
            min_quantity=Decimal("0.001"), max_quantity=Decimal("100"),
            min_notional=Decimal("5"), validation_status="VALIDATED",
        )
        approved_rule = rule_service.approve(
            rule_draft.id, approved_by="reservation-test-operator",
            approval_reason="Synthetic test-only market filters.",
        )
        yield _ReservationContext(
            portfolio_id, order_id, symbol, approved.id, approved_rule.id,
            runtime.session_factory,
        )
    finally:
        runtime.dispose()
        if admin_engine is not None and schema is not None:
            with admin_engine.begin() as connection:
                connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
            admin_engine.dispose()


def _add_order(
    session_factory,
    portfolio_id: str,
    symbol: str,
    *,
    side: str = "LONG",
    trade_action: str = "BUY",
    order_type: str = "LIMIT",
    quantity: Decimal = Decimal("0.1"),
    limit_price: Decimal | None = Decimal("100"),
    status: str = "AWAITING_PRICE",
) -> str:
    order_id = str(uuid4())
    with session_factory.begin() as session:
        session.add(
            PaperOrderModel(
                id=order_id,
                portfolio_id=portfolio_id,
                symbol=symbol,
                side=side,
                trade_action=trade_action,
                order_type=order_type,
                quantity=quantity,
                limit_price=limit_price,
                stop_price=Decimal("95"),
                status=status,
                idempotency_key=f"reservation-order-{uuid4()}",
                created_at=datetime.now(timezone.utc),
            )
        )
        session.flush()
        session.add(PaperOrderLifecycleModel(
            id=str(uuid4()), order_id=order_id,
            status=status, version=1, updated_at=datetime.now(timezone.utc),
        ))
    return order_id


def test_cash_reservation_service_requires_explicit_session_factory():
    with pytest.raises(TypeError):
        PaperCashReservationService()

    with pytest.raises(ValueError, match="fábrica de sesiones"):
        PaperCashReservationService(None)


def test_reserve_uses_approved_policy_and_persists_exact_cost_snapshot(reservation_context):
    _, order_id, _, policy_id, rule_id = reservation_context
    service = PaperCashReservationService(reservation_context.session_factory, )
    reservation = service.reserve(order_id, idempotency_key="reserve-cash-0001")

    assert reservation.status == "ACTIVE"
    assert reservation.cost_policy_id == policy_id
    assert reservation.cost_policy_version == 1
    assert reservation.notional == Decimal("10.00000000")
    assert reservation.fee_allowance == Decimal("0.01000000")
    assert reservation.slippage_allowance == Decimal("0.02000000")
    assert reservation.amount == Decimal("10.03000000")
    assert reservation.trading_rule_id == rule_id
    assert reservation.trading_rule_version == 1
    assert reservation.tick_size == Decimal("0.01000000")
    assert reservation.step_size == Decimal("0.00100000")
    assert reservation.min_quantity == Decimal("0.00100000")
    assert reservation.max_quantity == Decimal("100.00000000")
    assert reservation.min_notional == Decimal("5.00000000")

    with reservation_context.session_factory() as session:
        movement = session.scalar(select(PaperCashReservationMovementModel).where(
            PaperCashReservationMovementModel.reservation_id == str(reservation.id)
        ))
        state = session.scalar(select(PaperCashReservationStateModel).where(
            PaperCashReservationStateModel.reservation_id == str(reservation.id)
        ))
        assert movement is not None
        assert movement.movement_type == "RESERVED"
        assert movement.movement_sequence == 1
        assert movement.amount == reservation.amount
        assert state is not None
        assert state.status == "ACTIVE"
        assert state.remaining_amount == reservation.amount
        assert state.version == 1

    portfolio = PortfolioService(reservation_context.session_factory).get()
    assert portfolio.ledger_balance == Decimal("1000.00000000")
    assert portfolio.reserved_cash == Decimal("10.03000000")
    assert portfolio.available_balance == Decimal("989.97000000")


def test_reservation_is_idempotent_and_does_not_duplicate_rows(reservation_context):
    _, order_id, _, _, _ = reservation_context
    service = PaperCashReservationService(reservation_context.session_factory, )
    first = service.reserve(order_id, idempotency_key="reserve-cash-idempotent")
    second = service.reserve(order_id, idempotency_key="reserve-cash-idempotent")

    assert first.id == second.id
    with reservation_context.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(PaperCashReservationModel)) == 1


def test_reservation_rejects_reusing_key_for_another_order(reservation_context):
    portfolio_id, order_id, symbol, _, _ = reservation_context
    another_order = _add_order(reservation_context.session_factory, portfolio_id, symbol)
    service = PaperCashReservationService(reservation_context.session_factory, )
    service.reserve(order_id, idempotency_key="reserve-shared-key-01")

    with pytest.raises(CashReservationIdempotencyConflictError):
        service.reserve(another_order, idempotency_key="reserve-shared-key-01")


def test_reservation_rejects_second_reservation_for_same_order(reservation_context):
    _, order_id, _, _, _ = reservation_context
    service = PaperCashReservationService(reservation_context.session_factory, )
    service.reserve(order_id, idempotency_key="reserve-first-key-0001")

    with pytest.raises(CashReservationAlreadyExistsError):
        service.reserve(order_id, idempotency_key="reserve-second-key-001")


def test_reservation_fails_closed_without_approved_cost_policy(reservation_context):
    portfolio_id, _, _, _, _ = reservation_context
    symbol_without_policy = f"ETH{uuid4().hex[:8].upper()}USDT"
    order_id = _add_order(reservation_context.session_factory, portfolio_id, symbol_without_policy)

    with pytest.raises(CostPolicyNotApprovedError):
        PaperCashReservationService(reservation_context.session_factory, ).reserve(
            order_id, idempotency_key="reserve-no-policy-0001"
        )


@pytest.mark.parametrize(
    ("order_values", "expected_error"),
    [
        (
            {"trade_action": "SELL"},
            UnsupportedCashEstimateOrderError,
        ),
        (
            {"side": "SHORT", "order_type": "LIMIT", "limit_price": Decimal("100")},
            UnsupportedCashEstimateOrderError,
        ),
        (
            {"side": "LONG", "order_type": "MARKET", "limit_price": None},
            UnsupportedCashEstimateOrderError,
        ),
        (
            {"side": "LONG", "order_type": "LIMIT", "limit_price": Decimal("100"), "status": "CANCELLED"},
            CashReservationOrderStateError,
        ),
    ],
)
def test_reservation_rejects_unsupported_or_cancelled_order(
    reservation_context, order_values, expected_error
):
    portfolio_id, _, symbol, _, _ = reservation_context
    order_id = _add_order(reservation_context.session_factory, portfolio_id, symbol, **order_values)

    with pytest.raises(expected_error):
        PaperCashReservationService(reservation_context.session_factory, ).reserve(
            order_id, idempotency_key=f"reserve-invalid-{uuid4().hex[:12]}"
        )


def test_reservation_fails_closed_without_approved_market_rule(reservation_context):
    portfolio_id, _, _, _, _ = reservation_context
    symbol = f"NORULE{uuid4().hex[:8].upper()}USDT"
    order_id = _add_order(reservation_context.session_factory, portfolio_id, symbol)
    policy_service = PaperCostPolicyApprovalService(reservation_context.session_factory)
    policy_draft = policy_service.create_draft(
        symbol=symbol, quote_currency="USDT",
        fee_rate=Decimal("0"), slippage_buffer_rate=Decimal("0"),
    )
    policy_service.approve(
        policy_draft.id, approved_by="test-operator", approval_reason="Cost fixture only"
    )
    with pytest.raises(CashReservationTradingRuleNotApprovedError):
        PaperCashReservationService(reservation_context.session_factory, ).reserve(order_id, idempotency_key="reserve-no-market-rule")
    with reservation_context.session_factory() as session:
        assert session.scalar(
            select(func.count()).select_from(PaperCashReservationModel).where(
                PaperCashReservationModel.order_id == order_id
            )
        ) == 0


@pytest.mark.parametrize(
    ("quantity", "price"),
    [
        (Decimal("0.1005"), Decimal("100")),
        (Decimal("0.1"), Decimal("100.005")),
        (Decimal("0.0005"), Decimal("100")),
        (Decimal("101"), Decimal("100")),
        (Decimal("0.1"), Decimal("10")),
    ],
)
def test_reservation_rejects_market_rule_violations_without_creating_hold(
    reservation_context, quantity, price
):
    portfolio_id, _, symbol, _, _ = reservation_context
    order_id = _add_order(reservation_context.session_factory, portfolio_id, symbol, quantity=quantity, limit_price=price)
    with pytest.raises(CashReservationTradingRuleValidationError):
        PaperCashReservationService(reservation_context.session_factory, ).reserve(
            order_id, idempotency_key=f"reserve-invalid-market-{uuid4().hex[:8]}"
        )
    with reservation_context.session_factory() as session:
        assert session.scalar(
            select(func.count()).select_from(PaperCashReservationModel).where(
                PaperCashReservationModel.order_id == order_id
            )
        ) == 0


def test_reservation_rejects_stale_approved_market_rule(reservation_context):
    _, order_id, _, _, _ = reservation_context
    service = PaperCashReservationService(reservation_context.session_factory, max_rule_age=timedelta(microseconds=1))
    with pytest.raises(CashReservationTradingRuleStaleError):
        service.reserve(order_id, idempotency_key="reserve-stale-market-rule")


def test_reservation_rejects_insufficient_available_cash(reservation_context):
    portfolio_id, _, symbol, _, _ = reservation_context
    expensive_order = _add_order(reservation_context.session_factory, 
        portfolio_id,
        symbol,
        quantity=Decimal("20"),
        limit_price=Decimal("100"),
    )

    with pytest.raises(CashReservationInsufficientCashError):
        PaperCashReservationService(reservation_context.session_factory, ).reserve(
            expensive_order, idempotency_key="reserve-too-expensive-01"
        )


def test_cancel_releases_reservation_and_audits_in_same_transaction(reservation_context):
    _, order_id, _, _, _ = reservation_context
    reservation = PaperCashReservationService(reservation_context.session_factory, ).reserve(
        order_id, idempotency_key="reserve-before-cancel-01"
    )

    response = PaperOrderService(reservation_context.session_factory).cancel(
        order_id,
        CancelPaperOrderRequest(idempotency_key="cancel-reserved-order-01"),
    )
    assert response.status == "CANCELLED"

    with reservation_context.session_factory() as session:
        saved = session.get(PaperCashReservationModel, str(reservation.id))
        order = session.get(PaperOrderModel, str(order_id))
        event = session.scalar(
            select(PaperOrderEventModel).where(
                PaperOrderEventModel.idempotency_key == "cancel-reserved-order-01"
            )
        )
        assert saved.status == "RELEASED"
        assert saved.resolved_at is not None
        assert order.status == "CANCELLED"
        assert event.payload["cash_reservation_release"]["reservation_id"] == str(reservation.id)

    portfolio = PortfolioService(reservation_context.session_factory).get()
    assert portfolio.reserved_cash == Decimal("0E-8")
    assert portfolio.available_balance == Decimal("1000.00000000")


def test_cancel_releases_reservation_without_changing_market_rule_snapshot(reservation_context):
    _, order_id, _, _, rule_id = reservation_context
    reservation = PaperCashReservationService(reservation_context.session_factory, ).reserve(
        order_id, idempotency_key="reserve-market-snapshot-release"
    )
    before = (
        reservation.trading_rule_id, reservation.trading_rule_version,
        reservation.tick_size, reservation.step_size,
        reservation.min_quantity, reservation.max_quantity, reservation.min_notional,
    )
    PaperOrderService(reservation_context.session_factory).cancel(
        order_id, CancelPaperOrderRequest(idempotency_key="cancel-market-snapshot-release")
    )
    with reservation_context.session_factory() as session:
        saved = session.get(PaperCashReservationModel, str(reservation.id))
        after = (
            saved.trading_rule_id, saved.trading_rule_version, saved.tick_size,
            saved.step_size, saved.min_quantity, saved.max_quantity, saved.min_notional,
        )
        assert saved.status == "RELEASED"
        assert saved.trading_rule_id == str(rule_id)
        assert after == (str(before[0]), *before[1:])


def test_database_rejects_reservation_snapshot_that_differs_from_approved_rule(
    reservation_context,
):
    portfolio_id, _, symbol, policy_id, rule_id = reservation_context
    order_id = _add_order(reservation_context.session_factory, portfolio_id, symbol)
    with reservation_context.session_factory() as session:
        rule = session.get(PaperTradingRuleModel, str(rule_id))
    with pytest.raises(DBAPIError):
        with reservation_context.session_factory.begin() as write_session:
            write_session.add(
                PaperCashReservationModel(
                    id=str(uuid4()), portfolio_id=portfolio_id, order_id=order_id,
                    cost_policy_id=str(policy_id), cost_policy_version=1,
                    notional=Decimal("10"), fee_allowance=Decimal("0"),
                    slippage_allowance=Decimal("0"), trading_rule_id=str(rule_id),
                    trading_rule_version=1, tick_size=Decimal("0.05"),
                    min_price=rule.min_price, max_price=rule.max_price,
                    step_size=rule.step_size, min_quantity=rule.min_quantity,
                    max_quantity=rule.max_quantity, min_notional=rule.min_notional,
                    amount=Decimal("10"), currency="USDT", status="ACTIVE",
                    idempotency_key=f"mismatched-rule-snapshot-{uuid4()}",
                    created_at=datetime.now(timezone.utc), resolved_at=None,
                )
            )
            write_session.flush()


def test_reservation_market_rule_snapshot_cannot_be_modified(reservation_context):
    _, order_id, _, _, _ = reservation_context
    reservation = PaperCashReservationService(reservation_context.session_factory, ).reserve(
        order_id, idempotency_key="reserve-market-snapshot-immutable"
    )
    with pytest.raises(DBAPIError):
        with reservation_context.session_factory.begin() as session:
            session.execute(
                update(PaperCashReservationModel)
                .where(PaperCashReservationModel.id == str(reservation.id))
                .values(tick_size=Decimal("0.05"))
            )


def test_cancel_without_reservation_still_works(reservation_context):
    _, order_id, _, _, _ = reservation_context
    response = PaperOrderService(reservation_context.session_factory).cancel(
        order_id,
        CancelPaperOrderRequest(idempotency_key="cancel-unreserved-order-01"),
    )
    assert response.status == "CANCELLED"
    assert PortfolioService(reservation_context.session_factory).get().reserved_cash == Decimal("0")


def test_concurrent_orders_cannot_overreserve_portfolio_cash(reservation_context):
    portfolio_id, _, symbol, _, _ = reservation_context
    first_order = _add_order(reservation_context.session_factory, 
        portfolio_id, symbol, quantity=Decimal("0.6"), limit_price=Decimal("1000")
    )
    second_order = _add_order(reservation_context.session_factory, 
        portfolio_id, symbol, quantity=Decimal("0.6"), limit_price=Decimal("1000")
    )
    barrier = Barrier(2)

    def reserve(order_id: str, key: str):
        barrier.wait(timeout=10)
        return PaperCashReservationService(reservation_context.session_factory, ).reserve(order_id, idempotency_key=key)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(reserve, first_order, "reserve-concurrent-order-001"),
            executor.submit(reserve, second_order, "reserve-concurrent-order-002"),
        ]

    outcomes = []
    for future in futures:
        try:
            future.result(timeout=20)
            outcomes.append("SUCCESS")
        except CashReservationInsufficientCashError:
            outcomes.append("INSUFFICIENT_CASH")

    assert outcomes.count("SUCCESS") == 1
    assert outcomes.count("INSUFFICIENT_CASH") == 1
    portfolio = PortfolioService(reservation_context.session_factory).get()
    assert portfolio.reserved_cash == Decimal("601.80000000")
    assert portfolio.available_balance == Decimal("398.20000000")



def test_reservation_cost_snapshot_cannot_be_modified(reservation_context):
    _, order_id, _, _, _ = reservation_context
    reservation = PaperCashReservationService(reservation_context.session_factory, ).reserve(
        order_id, idempotency_key="reserve-immutable-snapshot-01"
    )

    with pytest.raises(DBAPIError):
        with reservation_context.session_factory.begin() as session:
            session.execute(
                update(PaperCashReservationModel)
                .where(PaperCashReservationModel.id == str(reservation.id))
                .values(
                    amount=Decimal("11.03"),
                    notional=Decimal("11"),
                )
            )

    with reservation_context.session_factory() as session:
        saved = session.get(PaperCashReservationModel, str(reservation.id))
        assert saved.amount == Decimal("10.03000000")
        assert saved.status == "ACTIVE"
        assert saved.trading_rule_id is not None
        assert saved.tick_size == Decimal("0.01000000")
        assert saved.trading_rule_version == 1
        assert saved.step_size == Decimal("0.00100000")

class _ReservationPercentPriceSelector:
    def __init__(self, reference=None, error=None, callback=None):
        self.reference = reference
        self.error = error
        self.callback = callback
        self.calls = []

    def get_reference(self, symbol, *, avg_price_mins):
        self.calls.append((symbol, avg_price_mins))
        if self.callback is not None:
            self.callback(symbol)
        if self.error is not None:
            raise self.error
        return self.reference


def _enable_percent_price_rule(session_factory, symbol, rule_id):
    now = datetime.now(timezone.utc)
    with session_factory.begin() as session:
        previous = session.scalar(
            select(PaperTradingRuleModel).where(
                PaperTradingRuleModel.symbol == symbol,
                PaperTradingRuleModel.status == "APPROVED",
            )
        )
        previous.status = "RETIRED"
        session.flush()
        session.add(PaperTradingRuleModel(
            id=str(uuid4()),
            symbol=symbol,
            quote_currency="USDT",
            base_asset=previous.base_asset,
            version=previous.version + 1,
            provider="BINANCE",
            source_reference="https://data-api.binance.vision",
            captured_at=now,
            tick_size=Decimal("0.01"),
            min_price=Decimal("0.01"), max_price=Decimal("1000000"),
            step_size=Decimal("0.001"),
            min_quantity=Decimal("0.001"),
            max_quantity=Decimal("100"),
            min_notional=Decimal("5"),
            percent_price_multiplier_up=Decimal("1.1"),
            percent_price_multiplier_down=Decimal("0.9"),
            percent_price_avg_price_mins=0,
            validation_status="VALIDATED",
            status="APPROVED",
            created_at=now,
            approved_at=now,
            approved_by="reservation-test-operator",
            approval_reason="Test-only approved PERCENT_PRICE rule",
        ))
    with session_factory() as session:
        return session.scalar(
            select(PaperTradingRuleModel).where(
                PaperTradingRuleModel.symbol == symbol,
                PaperTradingRuleModel.status == "APPROVED",
            )
        )


def _reservation_reference(symbol, *, price="100", age=timedelta(0)):
    from app.services.percent_price_reference_selector import PercentPriceReferenceSnapshot

    now = datetime.now(timezone.utc)
    timestamp = now - age
    return PercentPriceReferenceSnapshot(
        symbol=symbol,
        price=Decimal(price),
        source="BINANCE_LAST_TRADE",
        interval_minutes=0,
        source_timestamp=timestamp,
        received_at=now,
        metadata={"test_fixture": True},
    )


def test_reservation_accepts_and_persists_percent_price_evidence(reservation_context):
    _, order_id, symbol, _, _ = reservation_context
    rule = _enable_percent_price_rule(reservation_context.session_factory, symbol, str(uuid4()))
    selector = _ReservationPercentPriceSelector(_reservation_reference(symbol))
    service = PaperCashReservationService(reservation_context.session_factory, percent_price_selector=selector)

    reservation = service.reserve(order_id, idempotency_key="reserve-pct-accepted-01")

    with reservation_context.session_factory() as session:
        saved = session.get(PaperCashReservationModel, str(reservation.id))
        evidence = saved.percent_price_evidence
        assert evidence["applicable"] is True
        assert evidence["accepted"] is True
        assert evidence["rule_id"] == rule.id
        assert evidence["rule_version"] == rule.version
        assert evidence["source"] == "BINANCE_LAST_TRADE"
        assert evidence["lower_bound"] == "90.00000000"
        assert evidence["upper_bound"] == "110.00000000"
    assert selector.calls == [(symbol, 0)]



def test_percent_price_reservation_retry_is_idempotent_when_provider_is_unavailable(
    reservation_context,
):
    _, order_id, symbol, _, _ = reservation_context
    _enable_percent_price_rule(reservation_context.session_factory, symbol, str(uuid4()))
    selector = _ReservationPercentPriceSelector(_reservation_reference(symbol))
    service = PaperCashReservationService(reservation_context.session_factory, percent_price_selector=selector)

    first = service.reserve(order_id, idempotency_key="reserve-pct-provider-retry-01")
    selector.error = RuntimeError("provider unavailable on retry")

    second = service.reserve(order_id, idempotency_key="reserve-pct-provider-retry-01")

    assert second.id == first.id
    assert selector.calls == [(symbol, 0)]
    with reservation_context.session_factory() as session:
        assert session.scalar(
            select(func.count()).select_from(PaperCashReservationModel).where(
                PaperCashReservationModel.order_id == order_id
            )
        ) == 1

def test_reservation_rejects_percent_price_outside_bounds_without_hold(reservation_context):
    _, order_id, symbol, _, _ = reservation_context
    _enable_percent_price_rule(reservation_context.session_factory, symbol, str(uuid4()))
    selector = _ReservationPercentPriceSelector(_reservation_reference(symbol, price="120"))
    service = PaperCashReservationService(reservation_context.session_factory, percent_price_selector=selector)

    with pytest.raises(CashReservationPercentPriceError):
        service.reserve(order_id, idempotency_key="reserve-pct-outside-01")

    with reservation_context.session_factory() as session:
        assert session.scalar(
            select(func.count()).select_from(PaperCashReservationModel).where(
                PaperCashReservationModel.order_id == order_id
            )
        ) == 0


def test_reservation_fails_closed_when_percent_price_reference_unavailable(reservation_context):
    _, order_id, symbol, _, _ = reservation_context
    _enable_percent_price_rule(reservation_context.session_factory, symbol, str(uuid4()))
    selector = _ReservationPercentPriceSelector(error=RuntimeError("provider unavailable"))
    service = PaperCashReservationService(reservation_context.session_factory, percent_price_selector=selector)

    with pytest.raises(CashReservationPercentPriceError):
        service.reserve(order_id, idempotency_key="reserve-pct-unavailable-01")

    with reservation_context.session_factory() as session:
        assert session.scalar(
            select(func.count()).select_from(PaperCashReservationModel).where(
                PaperCashReservationModel.order_id == order_id
            )
        ) == 0

def _replace_approved_percent_price_rule(session_factory, symbol):
    now = datetime.now(timezone.utc)
    with session_factory.begin() as session:
        previous = session.scalar(
            select(PaperTradingRuleModel).where(
                PaperTradingRuleModel.symbol == symbol,
                PaperTradingRuleModel.status == "APPROVED",
            )
        )
        next_version = previous.version + 1
        previous.status = "RETIRED"
        session.flush()
        session.add(PaperTradingRuleModel(
            id=str(uuid4()), symbol=symbol, quote_currency="USDT",
            base_asset=previous.base_asset,
            version=next_version, provider="BINANCE",
            source_reference="https://data-api.binance.vision",
            captured_at=now, tick_size=Decimal("0.01"),
            min_price=Decimal("0.01"), max_price=Decimal("1000000"),
            step_size=Decimal("0.001"), min_quantity=Decimal("0.001"),
            max_quantity=Decimal("100"), min_notional=Decimal("5"),
            percent_price_multiplier_up=Decimal("1.2"),
            percent_price_multiplier_down=Decimal("0.8"),
            percent_price_avg_price_mins=0,
            validation_status="VALIDATED", status="APPROVED",
            created_at=now, approved_at=now,
            approved_by="reservation-test-operator",
            approval_reason="Concurrent replacement fixture",
        ))


def test_reservation_rejects_rule_change_during_reference_lookup(reservation_context):
    _, order_id, symbol, _, _ = reservation_context
    _enable_percent_price_rule(reservation_context.session_factory, symbol, str(uuid4()))
    selector = _ReservationPercentPriceSelector(
        _reservation_reference(symbol),
        callback=_replace_approved_percent_price_rule,
    )
    service = PaperCashReservationService(reservation_context.session_factory, percent_price_selector=selector)

    with pytest.raises(CashReservationPercentPriceError):
        service.reserve(order_id, idempotency_key="reserve-pct-rule-race-01")

    with reservation_context.session_factory() as session:
        assert session.scalar(
            select(func.count()).select_from(PaperCashReservationModel).where(
                PaperCashReservationModel.order_id == order_id
            )
        ) == 0



def test_cancellation_during_percent_price_lookup_prevents_reservation(reservation_context):
    _, order_id, symbol, _, _ = reservation_context
    _enable_percent_price_rule(reservation_context.session_factory, symbol, str(uuid4()))

    def cancel_while_reference_is_requested(_symbol):
        PaperOrderService(reservation_context.session_factory).cancel(
            order_id,
            CancelPaperOrderRequest(idempotency_key="cancel-during-reference-lookup"),
        )

    selector = _ReservationPercentPriceSelector(
        _reservation_reference(symbol),
        callback=cancel_while_reference_is_requested,
    )
    service = PaperCashReservationService(reservation_context.session_factory, percent_price_selector=selector)

    with pytest.raises(CashReservationOrderStateError):
        service.reserve(order_id, idempotency_key="reserve-after-concurrent-cancel")

    with reservation_context.session_factory() as session:
        order = session.get(PaperOrderModel, str(order_id))
        assert order.status == "CANCELLED"
        assert session.scalar(
            select(func.count()).select_from(PaperCashReservationModel).where(
                PaperCashReservationModel.order_id == order_id
            )
        ) == 0

def test_percent_price_reservation_evidence_is_immutable(reservation_context):
    _, order_id, symbol, _, _ = reservation_context
    _enable_percent_price_rule(reservation_context.session_factory, symbol, str(uuid4()))
    selector = _ReservationPercentPriceSelector(_reservation_reference(symbol))
    reservation = PaperCashReservationService(reservation_context.session_factory, 
        percent_price_selector=selector
    ).reserve(order_id, idempotency_key="reserve-pct-immutable-01")

    assert reservation.percent_price_evidence["accepted"] is True
    with pytest.raises(DBAPIError):
        with reservation_context.session_factory.begin() as session:
            session.execute(
                update(PaperCashReservationModel)
                .where(PaperCashReservationModel.id == str(reservation.id))
                .values(percent_price_evidence={"accepted": False})
            )


def test_concurrent_reservations_for_same_order_create_only_one_hold(reservation_context):
    _, order_id, symbol, _, _ = reservation_context
    _enable_percent_price_rule(reservation_context.session_factory, symbol, str(uuid4()))
    reference_barrier = Barrier(2)
    selector = _ReservationPercentPriceSelector(
        _reservation_reference(symbol),
        callback=lambda _symbol: reference_barrier.wait(timeout=10),
    )

    def reserve(key):
        return PaperCashReservationService(reservation_context.session_factory, 
            percent_price_selector=selector
        ).reserve(order_id, idempotency_key=key)

    outcomes = []
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(reserve, "reserve-same-order-race-a"),
            executor.submit(reserve, "reserve-same-order-race-b"),
        ]
        for future in futures:
            try:
                outcomes.append(("SUCCESS", future.result(timeout=20)))
            except (CashReservationAlreadyExistsError, CashReservationIdempotencyConflictError) as exc:
                outcomes.append(("CONFLICT", exc))

    assert [kind for kind, _ in outcomes].count("SUCCESS") == 1
    assert [kind for kind, _ in outcomes].count("CONFLICT") == 1
    with reservation_context.session_factory() as session:
        reservations = session.scalars(
            select(PaperCashReservationModel).where(
                PaperCashReservationModel.order_id == str(order_id)
            )
        ).all()
        assert len(reservations) == 1
        assert reservations[0].status == "ACTIVE"


def test_cancel_releases_percent_price_reservation_without_changing_evidence(reservation_context):
    _, order_id, symbol, _, _ = reservation_context
    _enable_percent_price_rule(reservation_context.session_factory, symbol, str(uuid4()))
    selector = _ReservationPercentPriceSelector(_reservation_reference(symbol))
    reservation = PaperCashReservationService(reservation_context.session_factory, 
        percent_price_selector=selector
    ).reserve(order_id, idempotency_key="reserve-pct-cancel-evidence-01")
    original_evidence = reservation.percent_price_evidence.copy()

    response = PaperOrderService(reservation_context.session_factory).cancel(
        order_id,
        CancelPaperOrderRequest(idempotency_key="cancel-pct-evidence-01"),
    )

    assert response.status == "CANCELLED"
    with reservation_context.session_factory() as session:
        saved = session.get(PaperCashReservationModel, str(reservation.id))
        assert saved.status == "RELEASED"
        assert saved.resolved_at is not None
        assert saved.percent_price_evidence == original_evidence
        assert saved.percent_price_evidence["accepted"] is True
        state = session.scalar(select(PaperCashReservationStateModel).where(
            PaperCashReservationStateModel.reservation_id == str(reservation.id)
        ))
        movements = session.scalars(select(PaperCashReservationMovementModel).where(
            PaperCashReservationMovementModel.reservation_id == str(reservation.id)
        ).order_by(PaperCashReservationMovementModel.movement_sequence)).all()
        assert state.status == "RESOLVED"
        assert state.remaining_amount == Decimal("0")
        assert state.version == 2
        assert [movement.movement_type for movement in movements] == ["RESERVED", "RELEASED"]
        assert [movement.amount for movement in movements] == [
            reservation.amount, reservation.amount
        ]
        execution_event = session.scalar(select(PaperExecutionEventModel).where(
            PaperExecutionEventModel.order_id == str(order_id)
        ))
        assert execution_event.event_type == "CANCELLED"

    assert PortfolioService(reservation_context.session_factory).get().reserved_cash == Decimal("0")


def test_reservation_fails_closed_when_approval_replaces_rule_during_reference_lookup(
    reservation_context,
):
    _, order_id, symbol, _, _ = reservation_context
    previous = _enable_percent_price_rule(reservation_context.session_factory, symbol, str(uuid4()))
    rule_service = PaperTradingRuleApprovalService(reservation_context.session_factory)
    replacement_draft = rule_service.create_draft(
        symbol=symbol,
        quote_currency="USDT",
        base_asset="BTC",
        provider="TEST_FIXTURE",
        source_reference="https://example.invalid/replacement-rule",
        captured_at=datetime.now(timezone.utc),
        tick_size=Decimal("0.01"),
        step_size=Decimal("0.001"),
        min_quantity=Decimal("0.001"),
        max_quantity=Decimal("100"),
        min_notional=Decimal("5"),
        min_price=Decimal("0.01"), max_price=Decimal("1000000"),
        validation_status="VALIDATED",
    )

    def approve_replacement(_symbol):
        rule_service.approve(
            replacement_draft.id,
            approved_by="reservation-race-test",
            approval_reason="Replace market rule during reference lookup",
        )

    selector = _ReservationPercentPriceSelector(
        _reservation_reference(symbol),
        callback=approve_replacement,
    )
    service = PaperCashReservationService(reservation_context.session_factory, percent_price_selector=selector)

    with pytest.raises(CashReservationPercentPriceError):
        service.reserve(
            order_id,
            idempotency_key="reserve-rule-approval-race-01",
        )

    with reservation_context.session_factory() as session:
        saved_previous = session.get(PaperTradingRuleModel, str(previous.id))
        saved_replacement = session.get(
            PaperTradingRuleModel, str(replacement_draft.id)
        )
        assert saved_previous.status == "RETIRED"
        assert saved_replacement.status == "APPROVED"
        assert session.scalar(
            select(func.count()).select_from(PaperCashReservationModel).where(
                PaperCashReservationModel.order_id == str(order_id)
            )
        ) == 0


def test_concurrent_cancel_requests_release_reservation_once(reservation_context):
    _, order_id, _, _, _ = reservation_context
    reservation = PaperCashReservationService(reservation_context.session_factory, ).reserve(
        order_id, idempotency_key="reserve-before-concurrent-cancel"
    )
    start = Barrier(2)
    request = CancelPaperOrderRequest(idempotency_key="concurrent-cancel-same-key")

    def cancel():
        start.wait(timeout=10)
        return PaperOrderService(reservation_context.session_factory).cancel(order_id, request)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(cancel) for _ in range(2)]
        responses = [future.result(timeout=20) for future in futures]

    assert {response.decision for response in responses} == {
        "CANCELLED", "ALREADY_CANCELLED"
    }
    with reservation_context.session_factory() as session:
        saved = session.get(PaperCashReservationModel, str(reservation.id))
        assert saved.status == "RELEASED"
        assert saved.resolved_at is not None
        events = session.scalars(
            select(PaperOrderEventModel).where(
                PaperOrderEventModel.order_id == str(order_id),
                PaperOrderEventModel.action == "CANCELLED",
            )
        ).all()
        assert len(events) == 1
        assert events[0].idempotency_key == "concurrent-cancel-same-key"

    portfolio = PortfolioService(reservation_context.session_factory).get()
    assert portfolio.reserved_cash == Decimal("0")
    assert portfolio.available_balance == Decimal("1000.00000000")


def test_cancel_idempotency_key_cannot_cancel_another_order(reservation_context):
    portfolio_id, first_order_id, symbol, _, _ = reservation_context
    second_order_id = _add_order(reservation_context.session_factory, portfolio_id, symbol)
    request = CancelPaperOrderRequest(idempotency_key="cancel-key-bound-to-first-order")
    service = PaperOrderService(reservation_context.session_factory)

    first = service.cancel(first_order_id, request)
    assert first.decision == "CANCELLED"

    with pytest.raises(PaperOrderIdempotencyConflictError):
        service.cancel(second_order_id, request)

    with reservation_context.session_factory() as session:
        second_order = session.get(PaperOrderModel, str(second_order_id))
        assert second_order.status == "AWAITING_PRICE"
        assert session.scalar(
            select(func.count()).select_from(PaperOrderEventModel).where(
                PaperOrderEventModel.idempotency_key == request.idempotency_key
            )
        ) == 1


def test_new_reservation_fails_closed_when_initial_ledger_snapshot_is_inconsistent(
    reservation_context,
):
    _, order_id, _, _, _ = reservation_context
    with reservation_context.session_factory.begin() as session:
        portfolio = session.query(PortfolioModel).one()
        portfolio.initial_balance = Decimal("1200")

    with pytest.raises(CashReservationLedgerInvariantError):
        PaperCashReservationService(reservation_context.session_factory, ).reserve(
            order_id, idempotency_key="reserve-ledger-mismatch-0001"
        )

    with reservation_context.session_factory() as session:
        assert session.query(PaperCashReservationModel).count() == 0


def test_idempotent_reservation_retry_returns_existing_snapshot_before_ledger_guard(
    reservation_context,
):
    _, order_id, _, _, _ = reservation_context
    service = PaperCashReservationService(reservation_context.session_factory, )
    first = service.reserve(order_id, idempotency_key="reserve-ledger-retry-0001")

    with reservation_context.session_factory.begin() as session:
        portfolio = session.query(PortfolioModel).one()
        portfolio.initial_balance = Decimal("1200")

    retry = service.reserve(order_id, idempotency_key="reserve-ledger-retry-0001")
    assert retry.id == first.id
    assert retry.status == "ACTIVE"


def test_cancel_releases_reservation_even_when_portfolio_ledger_is_corrupt(
    reservation_context,
):
    _, order_id, _, _, _ = reservation_context
    reservation = PaperCashReservationService(reservation_context.session_factory, ).reserve(
        order_id, idempotency_key="reserve-before-corrupt-ledger-cancel"
    )

    with reservation_context.session_factory.begin() as session:
        portfolio = session.get(PortfolioModel, reservation_context.portfolio_id)
        portfolio.initial_balance = Decimal("1200")

    response = PaperOrderService(reservation_context.session_factory).cancel(
        order_id,
        CancelPaperOrderRequest(
            idempotency_key="cancel-with-corrupt-ledger-must-release"
        ),
    )
    assert response.status == "CANCELLED"

    # A retry with the same key must remain idempotent even while the ledger
    # is inconsistent; it must not recreate the release or audit event.
    retry = PaperOrderService(reservation_context.session_factory).cancel(
        order_id,
        CancelPaperOrderRequest(
            idempotency_key="cancel-with-corrupt-ledger-must-release"
        ),
    )
    assert retry.decision == "ALREADY_CANCELLED"

    with reservation_context.session_factory() as session:
        saved_reservation = session.get(
            PaperCashReservationModel, str(reservation.id)
        )
        saved_order = session.get(PaperOrderModel, str(order_id))
        events = session.scalars(
            select(PaperOrderEventModel).where(
                PaperOrderEventModel.order_id == str(order_id),
                PaperOrderEventModel.action == "CANCELLED",
            )
        ).all()
        assert saved_reservation.status == "RELEASED"
        assert saved_reservation.resolved_at is not None
        assert saved_order.status == "CANCELLED"
        assert len(events) == 1

    reconciliation = PortfolioService(reservation_context.session_factory).reconcile()
    assert reconciliation.status == "INCONSISTENT"
    assert reconciliation.active_reserved_cash == Decimal("0")
    assert reconciliation.available_cash == Decimal("1000.00000000")
    assert "INITIAL_BALANCE_MISMATCH" in {
        issue.code for issue in reconciliation.issues
    }



def test_reservation_rolls_back_if_failure_occurs_after_reservation_insert(reservation_context):
    _, order_id, _, _, _ = reservation_context
    session_factory = reservation_context.session_factory
    flush_count = 0

    def fail_after_first_flush(_session, _flush_context):
        nonlocal flush_count
        flush_count += 1
        if flush_count == 1:
            raise RuntimeError("injected failure after reservation insert")

    # The first write flush persists the reservation row inside the still-open
    # transaction. The injected exception must roll that row back as well.
    event.listen(Session, "after_flush", fail_after_first_flush)
    try:
        with pytest.raises(RuntimeError, match="injected failure"):
            PaperCashReservationService(session_factory).reserve(
                order_id, idempotency_key="reserve-rollback-injected-0001"
            )
    finally:
        event.remove(Session, "after_flush", fail_after_first_flush)

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(PaperCashReservationModel)) == 0
        assert session.scalar(
            select(func.count()).select_from(PaperCashReservationMovementModel)
        ) == 0
        assert session.scalar(
            select(func.count()).select_from(PaperCashReservationStateModel)
        ) == 0
        lifecycle = session.scalar(
            select(PaperOrderLifecycleModel).where(
                PaperOrderLifecycleModel.order_id == order_id
            )
        )
        assert lifecycle.status == "AWAITING_PRICE"
        assert lifecycle.version == 1


def test_reservation_uses_lifecycle_not_legacy_order_status(reservation_context):
    _, order_id, _, _, _ = reservation_context
    with reservation_context.session_factory.begin() as session:
        order = session.get(PaperOrderModel, str(order_id))
        order.status = "CANCELLED"
        lifecycle = session.scalar(
            select(PaperOrderLifecycleModel).where(
                PaperOrderLifecycleModel.order_id == str(order_id)
            )
        )
        lifecycle.status = "AWAITING_PRICE"

    reservation = PaperCashReservationService(
        reservation_context.session_factory
    ).reserve(order_id, idempotency_key="reserve-lifecycle-authority-01")
    assert reservation.status == "ACTIVE"
    assert PortfolioService(reservation_context.session_factory).get().reserved_cash == reservation.amount


def test_reservation_rejects_cancelled_lifecycle_even_if_legacy_status_is_active(reservation_context):
    _, order_id, _, _, _ = reservation_context
    with reservation_context.session_factory.begin() as session:
        order = session.get(PaperOrderModel, str(order_id))
        order.status = "AWAITING_PRICE"
        lifecycle = session.scalar(
            select(PaperOrderLifecycleModel).where(
                PaperOrderLifecycleModel.order_id == str(order_id)
            )
        )
        lifecycle.status = "CANCELLED"

    with pytest.raises(CashReservationOrderStateError):
        PaperCashReservationService(
            reservation_context.session_factory
        ).reserve(order_id, idempotency_key="reserve-cancelled-lifecycle-01")

    with reservation_context.session_factory() as session:
        assert session.scalar(
            select(func.count()).select_from(PaperCashReservationModel).where(
                PaperCashReservationModel.order_id == str(order_id)
            )
        ) == 0


def test_reservation_fails_closed_when_lifecycle_is_missing(reservation_context):
    _, order_id, _, _, _ = reservation_context
    with reservation_context.session_factory.begin() as session:
        lifecycle = session.scalar(
            select(PaperOrderLifecycleModel).where(
                PaperOrderLifecycleModel.order_id == str(order_id)
            )
        )
        session.delete(lifecycle)

    with pytest.raises(CashReservationOrderStateError):
        PaperCashReservationService(
            reservation_context.session_factory
        ).reserve(order_id, idempotency_key="reserve-missing-lifecycle-01")

    with reservation_context.session_factory() as session:
        assert session.scalar(
            select(func.count()).select_from(PaperCashReservationModel).where(
                PaperCashReservationModel.order_id == str(order_id)
            )
        ) == 0
