from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient

from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.main import app
from app.db.models import (
    LedgerEntryModel, PaperAssetMovementModel, PaperCashReservationModel,
    PaperCashReservationMovementModel, PaperCashReservationStateModel,
    PaperCostPolicyModel, PaperExecutionEventModel, PaperFillModel,
    PaperOrderLifecycleModel, PaperOrderModel, PaperTradingRuleModel, PortfolioModel,
)
from trading_engine.domain_contracts import LedgerMovement
from app.services.paper_reconciliation_service import PaperReconciliationService
from app.services.portfolio_service import (
    InsufficientBalanceError,
    PortfolioLedgerInvariantError,
    PortfolioService,
)


client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_portfolio():
    Base.metadata.create_all(bind=engine)
    PortfolioService(SessionLocal).reset_for_tests()
    yield
    PortfolioService(SessionLocal).reset_for_tests()


def test_create_portfolio_uses_configurable_default_of_1000_usdt():
    response = client.post("/api/v1/portfolio", json={})
    assert response.status_code == 201
    payload = response.json()
    assert Decimal(payload["initial_balance"]) == Decimal("1000.00")
    assert Decimal(payload["available_balance"]) == Decimal("1000.00")
    assert payload["currency"] == "USDT"
    assert payload["persistence"] in {"POSTGRESQL", "SQLITE_LOCAL"}
    assert len(payload["ledger"]) == 1
    assert payload["ledger"][0]["entry_type"] == "INITIAL_DEPOSIT"


def test_create_portfolio_accepts_custom_initial_balance():
    response = client.post("/api/v1/portfolio", json={"initial_balance": "2500.50"})
    assert response.status_code == 201
    assert Decimal(response.json()["available_balance"]) == Decimal("2500.50")


def test_portfolio_cannot_be_created_twice():
    assert client.post("/api/v1/portfolio", json={}).status_code == 201
    assert client.post("/api/v1/portfolio", json={}).status_code == 409


def test_get_portfolio_before_creation_returns_404():
    assert client.get("/api/v1/portfolio").status_code == 404


def test_portfolio_survives_service_recreation():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1250"}).status_code == 201
    restarted_service = PortfolioService(SessionLocal)
    restored = restarted_service.get()
    assert restored.available_balance == Decimal("1250")
    assert len(restored.ledger) == 1


def test_deposit_increases_balance_and_is_recorded_once():
    assert client.post("/api/v1/portfolio", json={}).status_code == 201
    movement = {
        "amount": "250.25",
        "idempotency_key": "deposit-order-0001",
        "description": "Aporte de prueba",
    }
    first = client.post("/api/v1/portfolio/deposits", json=movement)
    second = client.post("/api/v1/portfolio/deposits", json=movement)
    assert first.status_code == 200
    assert second.status_code == 200
    assert Decimal(second.json()["available_balance"]) == Decimal("1250.25")
    assert len(second.json()["ledger"]) == 2


def test_withdrawal_decreases_balance_and_is_recorded_once():
    assert client.post("/api/v1/portfolio", json={}).status_code == 201
    movement = {
        "amount": "300",
        "idempotency_key": "withdraw-order-0001",
        "description": "Retiro de prueba",
    }
    first = client.post("/api/v1/portfolio/withdrawals", json=movement)
    second = client.post("/api/v1/portfolio/withdrawals", json=movement)
    assert first.status_code == 200
    assert second.status_code == 200
    assert Decimal(second.json()["available_balance"]) == Decimal("700")
    assert Decimal(second.json()["ledger"][-1]["amount"]) == Decimal("-300")
    assert len(second.json()["ledger"]) == 2


def test_withdrawal_cannot_make_balance_negative():
    assert client.post("/api/v1/portfolio", json={}).status_code == 201
    response = client.post(
        "/api/v1/portfolio/withdrawals",
        json={"amount": "1000.01", "idempotency_key": "withdraw-too-large-01"},
    )
    assert response.status_code == 409
    assert Decimal(client.get("/api/v1/portfolio").json()["available_balance"]) == Decimal("1000")


def test_idempotency_key_cannot_be_reused_with_different_data():
    assert client.post("/api/v1/portfolio", json={}).status_code == 201
    first = client.post(
        "/api/v1/portfolio/deposits",
        json={"amount": "100", "idempotency_key": "same-operation-0001"},
    )
    conflict = client.post(
        "/api/v1/portfolio/deposits",
        json={"amount": "200", "idempotency_key": "same-operation-0001"},
    )
    assert first.status_code == 200
    assert conflict.status_code == 409
    assert Decimal(client.get("/api/v1/portfolio").json()["available_balance"]) == Decimal("1100")


def test_movements_require_existing_portfolio_and_valid_amount():
    missing = client.post(
        "/api/v1/portfolio/deposits",
        json={"amount": "10", "idempotency_key": "deposit-before-create"},
    )
    invalid = client.post(
        "/api/v1/portfolio/deposits",
        json={"amount": "-10", "idempotency_key": "invalid-deposit-0001"},
    )
    assert missing.status_code == 404
    assert invalid.status_code == 422


def test_portfolio_reconciliation_reports_consistent_ledger():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    assert client.post(
        "/api/v1/portfolio/deposits",
        json={"amount": "250", "idempotency_key": "reconcile-deposit-01"},
    ).status_code == 200
    assert client.post(
        "/api/v1/portfolio/withdrawals",
        json={"amount": "100", "idempotency_key": "reconcile-withdraw-01"},
    ).status_code == 200

    response = client.get("/api/v1/portfolio/reconciliation")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "CONSISTENT"
    assert payload["ledger_entries"] == 3
    assert Decimal(payload["calculated_balance"]) == Decimal("1150")
    assert payload["issues"] == []


def test_portfolio_reconciliation_detects_initial_balance_mismatch():
    assert client.post("/api/v1/portfolio", json={}).status_code == 201
    with SessionLocal.begin() as session:
        portfolio = session.query(PortfolioModel).one()
        portfolio.initial_balance = Decimal("1200")

    response = client.get("/api/v1/portfolio/reconciliation")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "INCONSISTENT"
    assert "INITIAL_BALANCE_MISMATCH" in [issue["code"] for issue in payload["issues"]]


def test_portfolio_reconciliation_requires_existing_portfolio():
    response = client.get("/api/v1/portfolio/reconciliation")
    assert response.status_code == 404



def test_concurrent_withdrawals_cannot_overdraw_postgresql():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    barrier = Barrier(2)

    def withdraw(key: str):
        barrier.wait(timeout=10)
        return PortfolioService(SessionLocal).withdraw(
            LedgerMovement(
                amount=Decimal("1000"),
                idempotency_key=key,
                description="Retiro concurrente de prueba",
            )
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(withdraw, "concurrent-withdrawal-0001"),
            executor.submit(withdraw, "concurrent-withdrawal-0002"),
        ]

    outcomes = []
    for future in futures:
        try:
            future.result(timeout=20)
            outcomes.append("SUCCESS")
        except InsufficientBalanceError:
            outcomes.append("INSUFFICIENT_BALANCE")

    assert outcomes.count("SUCCESS") == 1
    assert outcomes.count("INSUFFICIENT_BALANCE") == 1
    portfolio = PortfolioService(SessionLocal).get()
    assert portfolio.available_balance == Decimal("0.00")
    assert len(portfolio.ledger) == 2



def test_concurrent_duplicate_deposits_are_recorded_once_postgresql():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    barrier = Barrier(2)
    request = LedgerMovement(
        amount=Decimal("125"),
        idempotency_key="concurrent-deposit-same-key",
        description="Depósito concurrente idempotente",
    )

    def deposit():
        barrier.wait(timeout=10)
        return PortfolioService(SessionLocal).deposit(request)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(deposit), executor.submit(deposit)]
        results = [future.result(timeout=20) for future in futures]

    assert all(result.available_balance == Decimal("1125.00") for result in results)
    portfolio = PortfolioService(SessionLocal).get()
    assert portfolio.available_balance == Decimal("1125.00")
    assert len(portfolio.ledger) == 2



def _create_active_reservation(amount: Decimal, *, currency: str = "USDT"):
    order_id = str(uuid4())
    now = datetime.now(timezone.utc)
    symbol = f"BTC{uuid4().hex[:8].upper()}USDT"
    policy_id = str(uuid4())
    with SessionLocal.begin() as session:
        portfolio = session.query(PortfolioModel).one()
        policy = PaperCostPolicyModel(
            id=policy_id,
            symbol=symbol,
            quote_currency="USDT",
            version=1,
            fee_rate=Decimal("0"),
            slippage_buffer_rate=Decimal("0"),
            status="APPROVED",
            created_at=now,
            approved_at=now,
            approved_by="portfolio-test-operator",
            approval_reason="Test fixture policy for cash reservation.",
        )
        order = PaperOrderModel(
            id=order_id,
            portfolio_id=portfolio.id,
            symbol=symbol,
            side="LONG",
            trade_action="BUY",
            order_type="LIMIT",
            quantity=Decimal("1"),
            limit_price=amount,
            stop_price=Decimal("1"),
            status="AWAITING_PRICE",
            idempotency_key=f"reserved-order-{uuid4()}",
            created_at=now,
        )
        rule = PaperTradingRuleModel(
            id=str(uuid4()), symbol=symbol, quote_currency="USDT",
            base_asset=symbol[:-4], version=1,
            provider="TEST_FIXTURE",
            source_reference="https://example.invalid/portfolio-market-rule-fixture",
            captured_at=now, tick_size=Decimal("0.01"), min_price=Decimal("0.01"),
            max_price=Decimal("1000000"), step_size=Decimal("0.001"),
            min_quantity=Decimal("0.001"), max_quantity=Decimal("100"),
            min_notional=Decimal("1"), status="APPROVED", created_at=now,
            approved_at=now, approved_by="portfolio-test-operator",
            approval_reason="Synthetic test-only market filters.",
        )
        session.add_all([policy, rule, order])
        session.flush()
        session.add(PaperOrderLifecycleModel(
            id=str(uuid4()), order_id=order_id,
            status="AWAITING_PRICE", version=1, updated_at=now,
        ))
        reservation_id = str(uuid4())
        session.add(
            PaperCashReservationModel(
                id=reservation_id,
                portfolio_id=portfolio.id,
                order_id=order_id,
                cost_policy_id=policy_id,
                cost_policy_version=1,
                notional=amount,
                fee_allowance=Decimal("0"),
                slippage_allowance=Decimal("0"),
                trading_rule_id=rule.id, trading_rule_version=rule.version,
                tick_size=rule.tick_size, step_size=rule.step_size,
                min_quantity=rule.min_quantity, max_quantity=rule.max_quantity,
                min_notional=rule.min_notional,
                min_price=rule.min_price,
                max_price=rule.max_price,
                amount=amount,
                currency=currency,
                status="ACTIVE",
                idempotency_key=f"cash-reservation-{uuid4()}",
                created_at=now,
                resolved_at=None,
            )
        )
        session.flush()
        session.add_all([
            PaperCashReservationMovementModel(
                id=str(uuid4()), reservation_id=reservation_id, order_id=order_id,
                movement_sequence=1, movement_type="RESERVED", amount=amount,
                currency=currency, fill_id=None, execution_event_id=None,
                idempotency_key=f"test-reserved-{uuid4()}",
                reason="Reserva inicial de fixture de cartera.", created_at=now,
            ),
            PaperCashReservationStateModel(
                id=str(uuid4()), reservation_id=reservation_id,
                status="ACTIVE", remaining_amount=amount, version=1, updated_at=now,
            ),
        ])
    return reservation_id, order_id


def _close_reservation_as_legacy(
    reservation_id: str, *, status: str, idempotency_key_override: str | None = None
):
    now = datetime.now(timezone.utc)
    with SessionLocal.begin() as session:
        reservation = session.get(PaperCashReservationModel, reservation_id)
        state = session.scalar(select(PaperCashReservationStateModel).where(
            PaperCashReservationStateModel.reservation_id == reservation_id
        ))
        reservation.status = status
        reservation.resolved_at = now
        state.status = "RESOLVED"
        state.remaining_amount = Decimal("0")
        state.version += 1
        session.add(PaperCashReservationMovementModel(
            id=str(uuid4()), reservation_id=reservation.id, order_id=reservation.order_id,
            movement_sequence=2, movement_type="LEGACY_CLOSED",
            amount=reservation.amount, currency=reservation.currency,
            fill_id=None, execution_event_id=None,
            idempotency_key=idempotency_key_override or f"migration-0022-closed-{reservation.id}",
            reason=f"Backfill 0022: cabecera histórica {status}; no se infiere liquidación ni liberación económica.",
            created_at=now,
        ))


def test_portfolio_separates_ledger_reserved_and_available_cash():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_active_reservation(Decimal("500"))

    payload = client.get("/api/v1/portfolio").json()
    assert Decimal(payload["ledger_balance"]) == Decimal("1000")
    assert Decimal(payload["reserved_cash"]) == Decimal("500")
    assert Decimal(payload["available_balance"]) == Decimal("500")


def test_withdrawal_cannot_consume_reserved_cash():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_active_reservation(Decimal("500"))

    rejected = client.post(
        "/api/v1/portfolio/withdrawals",
        json={"amount": "600", "idempotency_key": "withdraw-reserved-cash-01"},
    )
    assert rejected.status_code == 409
    assert Decimal(client.get("/api/v1/portfolio").json()["available_balance"]) == Decimal("500")

    accepted = client.post(
        "/api/v1/portfolio/withdrawals",
        json={"amount": "400", "idempotency_key": "withdraw-free-cash-01"},
    )
    assert accepted.status_code == 200
    payload = accepted.json()
    assert Decimal(payload["ledger_balance"]) == Decimal("600")
    assert Decimal(payload["reserved_cash"]) == Decimal("500")
    assert Decimal(payload["available_balance"]) == Decimal("100")


def test_concurrent_withdrawals_cannot_consume_active_reservations_postgresql():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_active_reservation(Decimal("500"))
    barrier = Barrier(2)

    def withdraw(key: str):
        barrier.wait(timeout=10)
        return PortfolioService(SessionLocal).withdraw(
            LedgerMovement(
                amount=Decimal("300"),
                idempotency_key=key,
                description="Retiro concurrente con efectivo reservado",
            )
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(withdraw, "reserved-concurrent-withdraw-01"),
            executor.submit(withdraw, "reserved-concurrent-withdraw-02"),
        ]

    outcomes = []
    for future in futures:
        try:
            future.result(timeout=20)
            outcomes.append("SUCCESS")
        except InsufficientBalanceError:
            outcomes.append("INSUFFICIENT_BALANCE")

    assert outcomes.count("SUCCESS") == 1
    assert outcomes.count("INSUFFICIENT_BALANCE") == 1
    portfolio = PortfolioService(SessionLocal).get()
    assert portfolio.ledger_balance == Decimal("700.00000000")
    assert portfolio.reserved_cash == Decimal("500.00000000")
    assert portfolio.available_balance == Decimal("200.00000000")


def test_reconciliation_includes_active_reservations():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_active_reservation(Decimal("500"))

    payload = client.get("/api/v1/portfolio/reconciliation").json()
    assert payload["status"] == "CONSISTENT"
    assert Decimal(payload["calculated_balance"]) == Decimal("1000")
    assert Decimal(payload["active_reserved_cash"]) == Decimal("500")
    assert Decimal(payload["available_cash"]) == Decimal("500")
    assert payload["issues"] == []


def test_reconciliation_fails_closed_when_reservation_projection_disagrees_with_movements():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_active_reservation(Decimal("500"))

    with SessionLocal.begin() as session:
        state = session.query(PaperCashReservationStateModel).one()
        state.remaining_amount = Decimal("400")

    payload = client.get("/api/v1/portfolio/reconciliation").json()
    assert payload["status"] == "INCONSISTENT"
    assert Decimal(payload["active_reserved_cash"]) == Decimal("500")
    assert Decimal(payload["available_cash"]) == Decimal("500")
    assert "RESERVATION_MOVEMENT_MISMATCH" in {
        issue["code"] for issue in payload["issues"]
    }


def test_reconciliation_detects_reservations_exceeding_ledger_cash():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_active_reservation(Decimal("1200"))

    payload = client.get("/api/v1/portfolio/reconciliation").json()
    assert payload["status"] == "INCONSISTENT"
    assert Decimal(payload["active_reserved_cash"]) == Decimal("1200")
    assert Decimal(payload["available_cash"]) == Decimal("-200")
    assert "RESERVATIONS_EXCEED_LEDGER_CASH" in [
        issue["code"] for issue in payload["issues"]
    ]


def test_database_rejects_reservation_currency_mismatch_with_market_rule():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201

    with pytest.raises(DBAPIError):
        _create_active_reservation(Decimal("100"), currency="USDC")


def test_database_rejects_mutation_of_active_reservation_market_rule_snapshot():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_active_reservation(Decimal("250"))

    with pytest.raises(DBAPIError):
        with SessionLocal.begin() as session:
            reservation = session.query(PaperCashReservationModel).one()
            reservation.step_size = Decimal("0.02")

    payload = client.get("/api/v1/portfolio/reconciliation").json()
    assert payload["status"] == "CONSISTENT"
    assert payload["issues"] == []


@pytest.mark.parametrize("movement_type", ["deposit", "withdraw"])
def test_cash_movements_fail_closed_when_ledger_initial_snapshot_is_corrupt(
    movement_type,
):
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    with SessionLocal.begin() as session:
        portfolio = session.query(PortfolioModel).one()
        portfolio.initial_balance = Decimal("1200")

    request = LedgerMovement(
        amount=Decimal("10"),
        idempotency_key=f"corrupt-ledger-{movement_type}-0001",
        description="Must not change an inconsistent ledger",
    )
    service = PortfolioService(SessionLocal)
    operation = service.deposit if movement_type == "deposit" else service.withdraw

    with pytest.raises(PortfolioLedgerInvariantError):
        operation(request)

    with SessionLocal() as session:
        entries = session.query(LedgerEntryModel).all()
        assert len(entries) == 1



@pytest.mark.parametrize(
    ("endpoint", "key"),
    [
        ("/api/v1/portfolio/deposits", "api-corrupt-ledger-deposit"),
        ("/api/v1/portfolio/withdrawals", "api-corrupt-ledger-withdraw"),
    ],
)
def test_cash_movement_api_returns_conflict_when_ledger_is_inconsistent(endpoint, key):
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    with SessionLocal.begin() as session:
        portfolio = session.query(PortfolioModel).one()
        portfolio.initial_balance = Decimal("1200")

    response = client.post(
        endpoint,
        json={"amount": "10", "idempotency_key": key, "description": "API invariant test"},
    )
    assert response.status_code == 409
    assert "inconsistencias" in response.json()["detail"]

    with SessionLocal() as session:
        assert session.query(LedgerEntryModel).count() == 1


def test_get_portfolio_returns_conflict_when_active_reservation_order_is_incompatible():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_active_reservation(Decimal("100"))
    with SessionLocal.begin() as session:
        order = session.query(PaperOrderModel).one()
        order.status = "CANCELLED"
        lifecycle = session.scalar(
            select(PaperOrderLifecycleModel).where(
                PaperOrderLifecycleModel.order_id == order.id
            )
        )
        lifecycle.status = "CANCELLED"

    response = client.get("/api/v1/portfolio")
    assert response.status_code == 409
    assert "reservas incompatibles" in response.json()["detail"]


def test_cash_movement_api_returns_conflict_when_active_reservation_is_incompatible():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_active_reservation(Decimal("100"))
    with SessionLocal.begin() as session:
        order = session.query(PaperOrderModel).one()
        order.status = "CANCELLED"
        lifecycle = session.scalar(
            select(PaperOrderLifecycleModel).where(
                PaperOrderLifecycleModel.order_id == order.id
            )
        )
        lifecycle.status = "CANCELLED"

    response = client.post(
        "/api/v1/portfolio/withdrawals",
        json={
            "amount": "10",
            "idempotency_key": "api-incompatible-reservation-withdraw",
            "description": "API reservation invariant test",
        },
    )
    assert response.status_code == 409
    assert "inconsistencias" in response.json()["detail"]

    with SessionLocal() as session:
        assert session.query(LedgerEntryModel).count() == 1



def test_deposit_rolls_back_if_failure_occurs_after_ledger_entry_insert():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    flush_count = 0

    def fail_after_first_flush(_session, _flush_context):
        nonlocal flush_count
        flush_count += 1
        if flush_count == 1:
            raise RuntimeError("injected failure after ledger movement insert")

    # The ledger row is flushed inside _record_movement's transaction.
    # An exception at this point must leave only the original initial deposit.
    event.listen(Session, "after_flush", fail_after_first_flush)
    try:
        with pytest.raises(RuntimeError, match="injected failure"):
            PortfolioService(SessionLocal).deposit(
                LedgerMovement(
                    amount=Decimal("125"),
                    idempotency_key="deposit-rollback-injected-0001",
                    description="Depósito con fallo inyectado",
                )
            )
    finally:
        event.remove(Session, "after_flush", fail_after_first_flush)

    with SessionLocal() as session:
        entries = session.scalars(
            select(LedgerEntryModel).order_by(LedgerEntryModel.created_at)
        ).all()
        assert len(entries) == 1
        assert entries[0].entry_type == "INITIAL_DEPOSIT"
        assert entries[0].amount == Decimal("1000")

    portfolio = PortfolioService(SessionLocal).get()
    assert portfolio.ledger_balance == Decimal("1000.00000000")
    assert portfolio.available_balance == Decimal("1000.00000000")


def test_withdrawal_rolls_back_if_failure_occurs_after_ledger_entry_insert():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    flush_count = 0

    def fail_after_first_flush(_session, _flush_context):
        nonlocal flush_count
        flush_count += 1
        if flush_count == 1:
            raise RuntimeError("injected failure after withdrawal ledger insert")

    # The withdrawal is inserted and flushed inside _record_movement's transaction.
    # An exception at this point must leave the initial deposit and balance untouched.
    event.listen(Session, "after_flush", fail_after_first_flush)
    try:
        with pytest.raises(RuntimeError, match="injected failure"):
            PortfolioService(SessionLocal).withdraw(
                LedgerMovement(
                    amount=Decimal("125"),
                    idempotency_key="withdrawal-rollback-injected-0001",
                    description="Retiro con fallo inyectado",
                )
            )
    finally:
        event.remove(Session, "after_flush", fail_after_first_flush)

    with SessionLocal() as session:
        entries = session.scalars(
            select(LedgerEntryModel).order_by(LedgerEntryModel.created_at)
        ).all()
        assert len(entries) == 1
        assert entries[0].entry_type == "INITIAL_DEPOSIT"
        assert entries[0].amount == Decimal("1000")

    portfolio = PortfolioService(SessionLocal).get()
    assert portfolio.ledger_balance == Decimal("1000.00000000")
    assert portfolio.available_balance == Decimal("1000.00000000")

def test_create_portfolio_rolls_back_if_failure_occurs_after_initial_ledger_insert():
    flush_count = 0

    def fail_after_ledger_flush(_session, _flush_context):
        nonlocal flush_count
        flush_count += 1
        if flush_count == 2:
            raise RuntimeError("injected failure after initial ledger insert")

    # The portfolio row is flushed first and the initial ledger row second.
    # A failure after the second flush must roll back both records.
    event.listen(Session, "after_flush", fail_after_ledger_flush)
    try:
        with pytest.raises(RuntimeError, match="injected failure"):
            client.post("/api/v1/portfolio", json={"initial_balance": "1000"})
    finally:
        event.remove(Session, "after_flush", fail_after_ledger_flush)

    with SessionLocal() as session:
        assert session.query(PortfolioModel).count() == 0
        assert session.query(LedgerEntryModel).count() == 0

    assert client.get("/api/v1/portfolio").status_code == 404



@pytest.mark.parametrize("legacy_status", ["RELEASED", "CONSUMED"])
def test_paper_reconciliation_reader_preserves_legacy_closed_reservation_status(legacy_status):
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    reservation_id, _ = _create_active_reservation(Decimal("100"))
    _close_reservation_as_legacy(reservation_id, status=legacy_status)

    report = PaperReconciliationService(SessionLocal).reconcile()

    assert report.status == "CONSISTENT", [issue.code for issue in report.issues]


def test_paper_reconciliation_reader_rejects_non_migration_legacy_closed_marker():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    reservation_id, _ = _create_active_reservation(Decimal("100"))
    _close_reservation_as_legacy(
        reservation_id, status="RELEASED", idempotency_key_override="runtime-forged-legacy-close"
    )

    report = PaperReconciliationService(SessionLocal).reconcile()

    assert report.status == "INCONSISTENT"
    assert "RESERVATION_LEGACY_CLOSED_INVALID" in {issue.code for issue in report.issues}


def test_paper_reconciliation_reader_reports_empty_economic_books_consistent():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    report = PaperReconciliationService(SessionLocal).reconcile()
    assert report.status == "CONSISTENT"
    assert report.ledger_entries_checked == 1
    assert report.fills_checked == 0
    assert report.asset_movements_checked == 0
    assert report.reservations_checked == 0
    assert report.issues == ()


def test_paper_reconciliation_reader_is_read_only_and_does_not_lock_rows():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    statements = []

    def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement.upper())

    event.listen(engine, "before_cursor_execute", capture)
    try:
        report = PaperReconciliationService(SessionLocal).reconcile()
    finally:
        event.remove(engine, "before_cursor_execute", capture)

    assert report.status == "CONSISTENT"
    assert not any(" FOR UPDATE" in statement for statement in statements)
    assert not any(statement.lstrip().startswith(("INSERT", "UPDATE", "DELETE")) for statement in statements)
    with SessionLocal() as session:
        assert session.query(LedgerEntryModel).count() == 1


def test_paper_reconciliation_reader_includes_active_reservation_without_mutating_it():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_active_reservation(Decimal("500"))

    report = PaperReconciliationService(SessionLocal).reconcile()
    assert report.status == "CONSISTENT"
    assert report.reservations_checked == 1
    assert report.reservation_movements_checked == 1
    assert report.issues == ()



def test_paper_reconciliation_reader_detects_reservation_projection_mismatch():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_active_reservation(Decimal("500"))
    with SessionLocal.begin() as session:
        state = session.query(PaperCashReservationStateModel).one()
        state.remaining_amount = Decimal("499")

    report = PaperReconciliationService(SessionLocal).reconcile()
    assert report.status == "INCONSISTENT"
    assert "RESERVATION_PROJECTION_MISMATCH" in {issue.code for issue in report.issues}



def _create_fully_reconciled_buy_fill(*, ledger_amount=Decimal("-101"), asset_amount=Decimal("0.01"), consumed_amount=Decimal("101"), include_consumed_movement=True, consumed_event_id_override=None, reservation_status="CONSUMED", add_nonterminal_release=False, add_terminal_release=False, lifecycle_status_override=None):
    now = datetime.now(timezone.utc)
    ids = {key: str(uuid4()) for key in (
        "order", "rule", "event", "fill", "reservation",
        "asset_movement", "ledger", "reserved_movement", "consumed_movement",
        "state", "policy", "release_event",
    )}
    with SessionLocal.begin() as session:
        portfolio = session.query(PortfolioModel).one()
        session.add_all([
            PaperCostPolicyModel(
                id=ids["policy"], symbol="BTCUSDT", quote_currency="USDT",
                version=1, fee_rate=Decimal("0.01"),
                slippage_buffer_rate=Decimal("0"), status="APPROVED",
                created_at=now, approved_at=now, approved_by="test-operator",
                approval_reason="Test-only approved cost policy.",
            ),
            PaperTradingRuleModel(
                id=ids["rule"], symbol="BTCUSDT", quote_currency="USDT",
                base_asset="BTC", version=1, provider="TEST_FIXTURE",
                source_reference="test://btc-usdt-rule", captured_at=now,
                tick_size=Decimal("0.01"), min_price=Decimal("0.01"),
                max_price=Decimal("1000000"), step_size=Decimal("0.00001"),
                min_quantity=Decimal("0.00001"), max_quantity=Decimal("100"),
                min_notional=Decimal("1"), validation_status="VALIDATED",
                status="APPROVED", created_at=now, approved_at=now,
                approved_by="test-operator", approval_reason="Test-only market rule.",
            ),
            PaperOrderModel(
                id=ids["order"], portfolio_id=portfolio.id, symbol="BTCUSDT",
                side="LONG", trade_action="BUY", order_type="LIMIT",
                quantity=Decimal("0.01"), limit_price=Decimal("10000"),
                stop_price=Decimal("1"), status="AWAITING_PRICE",
                idempotency_key=f"test-fill-order-{ids['order']}", created_at=now,
            ),
        ])
        session.flush()
        session.add_all([
            PaperOrderLifecycleModel(
                id=str(uuid4()), order_id=ids["order"], status=lifecycle_status_override or "FILLED",
                version=2, updated_at=now,
            ),
            PaperExecutionEventModel(
                id=ids["event"], order_id=ids["order"], event_type="FILLED",
                from_status="OPEN", to_status="FILLED",
                idempotency_key=f"test-fill-event-{ids['event']}",
                payload={"test_fixture": True}, created_at=now,
            ),
        ])
        session.flush()
        if add_terminal_release or add_nonterminal_release:
            release_from_status = "FILLED" if add_terminal_release else "OPEN"
            release_to_status = "CANCELLED" if add_terminal_release else "PARTIALLY_FILLED"
            release_event_type = "CANCELLED" if add_terminal_release else "PARTIALLY_FILLED"
            session.add(PaperExecutionEventModel(
                id=ids["release_event"], order_id=ids["order"], event_type=release_event_type,
                from_status=release_from_status, to_status=release_to_status,
                idempotency_key=f"test-release-event-{ids['release_event']}",
                payload={"test_fixture": True, "terminal_release": True}, created_at=now,
            ))
            session.flush()
        if consumed_event_id_override is not None:
            session.add(PaperExecutionEventModel(
                id=consumed_event_id_override, order_id=ids["order"], event_type="PARTIALLY_FILLED",
                from_status="OPEN", to_status="PARTIALLY_FILLED",
                idempotency_key=f"test-fill-event-other-{consumed_event_id_override}",
                payload={"test_fixture": True, "alternate_event": True}, created_at=now,
            ))
            session.flush()
        session.add(PaperFillModel(
            id=ids["fill"], order_id=ids["order"], execution_event_id=ids["event"],
            symbol="BTCUSDT", side="LONG", trade_action="BUY",
            base_asset="BTC", quote_asset="USDT", trading_rule_id=ids["rule"],
            trading_rule_version=1, fill_sequence=1,
            quantity=Decimal("0.01"), price=Decimal("10000"),
            quote_quantity=Decimal("100"), fee_amount=Decimal("1"),
            fee_currency="USDT", idempotency_key=f"test-fill-{ids['fill']}",
            executed_at=now, created_at=now,
        ))
        session.flush()
        session.add(PaperCashReservationModel(
            id=ids["reservation"], portfolio_id=portfolio.id,
            order_id=ids["order"], cost_policy_id=ids["policy"],
            cost_policy_version=1, notional=Decimal("100"),
            fee_allowance=Decimal("1"), slippage_allowance=Decimal("0"),
            trading_rule_id=ids["rule"], trading_rule_version=1,
            tick_size=Decimal("0.01"), step_size=Decimal("0.00001"),
            min_quantity=Decimal("0.00001"), max_quantity=Decimal("100"),
            min_notional=Decimal("1"), min_price=Decimal("0.01"),
            max_price=Decimal("1000000"), amount=Decimal("101"),
            currency="USDT", status=reservation_status,
            idempotency_key=f"test-reservation-{ids['reservation']}",
            created_at=now, resolved_at=now,
        ))
        if ledger_amount is not None:
            session.add(LedgerEntryModel(
                id=ids["ledger"], portfolio_id=portfolio.id, order_id=ids["order"],
                fill_id=ids["fill"], entry_type="PAPER_BUY_SETTLEMENT",
                amount=ledger_amount, currency="USDT",
                description="Test-only PAPER BUY settlement.",
                idempotency_key=f"test-ledger-{ids['ledger']}", created_at=now,
            ))
        session.flush()
        if asset_amount is not None:
            session.add(PaperAssetMovementModel(
                id=ids["asset_movement"], portfolio_id=portfolio.id,
                order_id=ids["order"], fill_id=ids["fill"], asset="BTC",
                amount=asset_amount, movement_type="FILL_BUY",
                idempotency_key=f"test-asset-{ids['asset_movement']}", created_at=now,
            ))
        session.flush()
        session.add_all([
            PaperCashReservationMovementModel(
                id=ids["reserved_movement"], reservation_id=ids["reservation"],
                order_id=ids["order"], movement_sequence=1,
                movement_type="RESERVED", amount=Decimal("101"), currency="USDT",
                fill_id=None, execution_event_id=None,
                idempotency_key=f"test-reserved-{ids['reserved_movement']}",
                reason="Test-only initial reservation.", created_at=now,
            ),
            *([PaperCashReservationMovementModel(
                id=ids["consumed_movement"], reservation_id=ids["reservation"],
                order_id=ids["order"], movement_sequence=2,
                movement_type="CONSUMED", amount=consumed_amount, currency="USDT",
                fill_id=ids["fill"], execution_event_id=consumed_event_id_override or ids["event"],
                idempotency_key=f"test-consumed-{ids['consumed_movement']}",
                reason="Test-only fill settlement.", created_at=now,
            )] if include_consumed_movement else []),
            PaperCashReservationStateModel(
                id=ids["state"], reservation_id=ids["reservation"],
                status="RESOLVED", remaining_amount=Decimal("0"),
                version=2, updated_at=now,
            ),
        ])
        if add_terminal_release:
            session.add(PaperCashReservationMovementModel(
                id=str(uuid4()), reservation_id=ids["reservation"],
                order_id=ids["order"], movement_sequence=3,
                movement_type="RELEASED", amount=Decimal("1"), currency="USDT",
                fill_id=None, execution_event_id=ids["release_event"],
                idempotency_key=f"test-terminal-release-{uuid4()}",
                reason="Test-only terminal release.", created_at=now,
            ))
        if add_nonterminal_release:
            session.add(PaperCashReservationMovementModel(
                id=str(uuid4()), reservation_id=ids["reservation"],
                order_id=ids["order"], movement_sequence=3,
                movement_type="RELEASED", amount=Decimal("1"), currency="USDT",
                fill_id=None, execution_event_id=ids["release_event"],
                idempotency_key=f"test-release-{uuid4()}",
                reason="Test-only invalid nonterminal release.", created_at=now,
            ))
    return ids


def test_paper_reconciliation_reader_accepts_fully_linked_buy_fill():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_fully_reconciled_buy_fill()

    report = PaperReconciliationService(SessionLocal).reconcile()

    assert report.status == "CONSISTENT"
    assert report.ledger_entries_checked == 2
    assert report.fills_checked == 1
    assert report.asset_movements_checked == 1
    assert report.reservations_checked == 1
    assert report.reservation_movements_checked == 2
    assert report.issues == ()


def test_paper_reconciliation_reader_rejects_consumption_linked_to_different_order_event():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    ids = {key: str(uuid4()) for key in ("alternate_event",)}
    _create_fully_reconciled_buy_fill(consumed_event_id_override=ids["alternate_event"])

    report = PaperReconciliationService(SessionLocal).reconcile()

    assert report.status == "INCONSISTENT"
    assert "RESERVATION_CONSUMPTION_EVENT_MISMATCH" in {issue.code for issue in report.issues}


def test_paper_reconciliation_reader_rejects_wrong_reservation_terminal_status():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_fully_reconciled_buy_fill(reservation_status="RELEASED")

    report = PaperReconciliationService(SessionLocal).reconcile()

    assert report.status == "INCONSISTENT"
    assert "RESERVATION_STATUS_MISMATCH" in {issue.code for issue in report.issues}


def test_paper_reconciliation_reader_rejects_nonterminal_or_inexact_release():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_fully_reconciled_buy_fill(add_nonterminal_release=True)

    report = PaperReconciliationService(SessionLocal).reconcile()

    codes = {issue.code for issue in report.issues}
    assert report.status == "INCONSISTENT"
    assert "RESERVATION_RELEASE_NOT_TERMINAL" in codes
    assert "RESERVATION_RELEASE_AMOUNT_MISMATCH" in codes








def test_paper_reconciliation_reader_rejects_release_lifecycle_status_mismatch():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_fully_reconciled_buy_fill(
        consumed_amount=Decimal("100"),
        reservation_status="RELEASED",
        add_terminal_release=True,
        lifecycle_status_override="EXPIRED",
    )

    report = PaperReconciliationService(SessionLocal).reconcile()

    assert report.status == "INCONSISTENT"
    assert "RESERVATION_RELEASE_LIFECYCLE_MISMATCH" in {issue.code for issue in report.issues}


def test_paper_reconciliation_reader_detects_incorrect_buy_fill_reservation_consumption_amount():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_fully_reconciled_buy_fill(consumed_amount=Decimal("100"))

    report = PaperReconciliationService(SessionLocal).reconcile()

    issue_codes = {issue.code for issue in report.issues}
    assert report.status == "INCONSISTENT"
    assert "RESERVATION_CONSUMPTION_AMOUNT" in issue_codes
    assert "RESERVATION_PROJECTION_MISMATCH" in issue_codes


def test_paper_reconciliation_reader_detects_missing_buy_fill_reservation_consumption():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_fully_reconciled_buy_fill(include_consumed_movement=False)

    report = PaperReconciliationService(SessionLocal).reconcile()

    assert report.status == "INCONSISTENT"
    assert "FILL_RESERVATION_CARDINALITY" in {issue.code for issue in report.issues}


def test_paper_reconciliation_reader_detects_missing_buy_fill_ledger_posting():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_fully_reconciled_buy_fill(ledger_amount=None)

    report = PaperReconciliationService(SessionLocal).reconcile()

    assert report.status == "INCONSISTENT"
    assert "FILL_LEDGER_CARDINALITY" in {issue.code for issue in report.issues}


def test_paper_reconciliation_reader_detects_buy_fill_ledger_amount_mismatch():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_fully_reconciled_buy_fill(ledger_amount=Decimal("-100"))

    report = PaperReconciliationService(SessionLocal).reconcile()

    assert report.status == "INCONSISTENT"
    assert "FILL_LEDGER_MISMATCH" in {issue.code for issue in report.issues}



def test_paper_reconciliation_reader_detects_missing_buy_fill_asset_movement():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_fully_reconciled_buy_fill(asset_amount=None)

    report = PaperReconciliationService(SessionLocal).reconcile()

    assert report.status == "INCONSISTENT"
    assert "FILL_ASSET_CARDINALITY" in {issue.code for issue in report.issues}


def test_portfolio_reconciliation_accepts_linked_paper_buy_settlement():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_fully_reconciled_buy_fill()

    response = client.get("/api/v1/portfolio/reconciliation")

    assert response.status_code == 200
    assert response.json()["status"] == "CONSISTENT"
    assert response.json()["issues"] == []


def test_deposit_after_paper_buy_settlement_remains_available():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    _create_fully_reconciled_buy_fill()

    response = client.post(
        "/api/v1/portfolio/deposits",
        json={"amount": "50", "idempotency_key": "deposit-after-paper-buy-settlement"},
    )

    assert response.status_code == 200
    assert Decimal(response.json()["ledger_balance"]) == Decimal("949")
    assert Decimal(response.json()["available_balance"]) == Decimal("949")
    assert any(
        entry["entry_type"] == "PAPER_BUY_SETTLEMENT"
        for entry in response.json()["ledger"]
    )
