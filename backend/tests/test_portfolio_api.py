from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.db.base import Base
from app.db.session import engine
from app.main import app
from app.services.portfolio_service import PortfolioService, portfolio_service


client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_portfolio():
    Base.metadata.create_all(bind=engine)
    portfolio_service.reset_for_tests()
    yield
    portfolio_service.reset_for_tests()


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
    restarted_service = PortfolioService()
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
