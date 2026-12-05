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
