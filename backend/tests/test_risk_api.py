from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.db.base import Base
from app.db.models import PaperPositionModel
from app.schemas.positions import ClosePaperPositionRequest, OpenPaperPositionRequest
from app.services.paper_position_service import (
    PaperPositionService, PositionRiskRejectedError, PositionIdempotencyConflictError,
    PositionAlreadyClosedError,
)
from app.db.session import SessionLocal, engine
from app.main import app
from app.schemas.risk import RiskCheckRequest
from app.services.risk_service import calculate_position_size
from app.services.portfolio_service import portfolio_service

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_risk_test_state():
    Base.metadata.create_all(bind=engine)
    portfolio_service.reset_for_tests()
    yield
    portfolio_service.reset_for_tests()


def test_position_size_obeys_risk_and_exposure_caps():
    request = RiskCheckRequest(side="LONG", entry_price="100", stop_price="95")
    result = calculate_position_size(request, equity=Decimal("1000"), existing_exposure=Decimal("0"))
    assert result.equity_used == Decimal("1000")
    assert result.max_risk_amount == Decimal("10.00")
    assert result.max_position_notional == Decimal("100.00")
    assert result.suggested_quantity == Decimal("1.00000000")
    assert result.estimated_notional == Decimal("100.00")
    assert result.estimated_total_loss == Decimal("5.00")
    assert result.approved_for_simulation is False
    assert result.leverage_allowed is False


def test_short_position_uses_stop_above_entry():
    request = RiskCheckRequest(side="SHORT", entry_price="100", stop_price="105")
    result = calculate_position_size(request, equity=Decimal("2000"), existing_exposure=Decimal("0"))
    assert result.max_risk_amount == Decimal("20.00")
    assert result.suggested_quantity == Decimal("2.00000000")


def test_costs_reduce_quantity_and_are_included_in_risk_budget():
    request = RiskCheckRequest(
        side="LONG", entry_price="100", stop_price="90",
        round_trip_fee_bps="10", round_trip_spread_bps="5", round_trip_slippage_bps="5",
    )
    result = calculate_position_size(request, equity=Decimal("1000"), existing_exposure=Decimal("0"))
    assert result.estimated_cost_per_unit == Decimal("0.200")
    assert result.suggested_quantity == Decimal("0.98039215")
    assert result.estimated_total_loss <= result.max_risk_amount


def test_persisted_exposure_reduces_remaining_capacity_and_caller_cannot_override_it():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    portfolio_id = client.get("/api/v1/portfolio").json()["id"]
    with SessionLocal.begin() as session:
        session.add_all([
            PaperPositionModel(
                id=str(uuid4()), portfolio_id=portfolio_id, symbol="BTCUSDT", side="LONG",
                quantity=Decimal("0.3"), entry_price=Decimal("100"), notional_usdt=Decimal("30"),
                status="OPEN",
            ),
            PaperPositionModel(
                id=str(uuid4()), portfolio_id=portfolio_id, symbol="ETHUSDT", side="SHORT",
                quantity=Decimal("0.2"), entry_price=Decimal("100"), notional_usdt=Decimal("20"),
                status="OPEN",
            ),
            PaperPositionModel(
                id=str(uuid4()), portfolio_id=portfolio_id, symbol="SOLUSDT", side="LONG",
                quantity=Decimal("0.7"), entry_price=Decimal("100"), notional_usdt=Decimal("70"),
                status="CLOSED",
            ),
        ])
    response = client.post("/api/v1/risk/position-size", json={
        "side": "LONG", "entry_price": "100", "stop_price": "95",
        "equity": "999999", "existing_exposure": "0",
    })
    assert response.status_code == 200
    payload = response.json()
    assert Decimal(payload["equity_used"]) == Decimal("1000")
    assert Decimal(payload["existing_exposure"]) == Decimal("50")
    assert Decimal(payload["remaining_exposure_capacity"]) == Decimal("50")
    assert Decimal(payload["suggested_quantity"]) == Decimal("0.50000000")


def test_risk_endpoint_requires_existing_portfolio():
    response = client.post("/api/v1/risk/position-size", json={
        "side": "LONG", "entry_price": "100", "stop_price": "95",
    })
    assert response.status_code == 404


def test_long_with_stop_above_entry_is_rejected():
    with pytest.raises(ValidationError):
        RiskCheckRequest(side="LONG", entry_price="100", stop_price="101")


def test_negative_or_excessive_cost_inputs_are_rejected():
    with pytest.raises(ValidationError):
        RiskCheckRequest(side="LONG", entry_price="100", stop_price="95", round_trip_fee_bps="-1")


def test_risk_endpoint_is_informative_and_never_approves_execution():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    response = client.post("/api/v1/risk/position-size", json={
        "side": "LONG", "entry_price": "100", "stop_price": "95", "round_trip_fee_bps": "10",
    })
    assert response.status_code == 200
    assert response.json()["approved_for_simulation"] is False
    assert response.json()["leverage_allowed"] is False
    assert response.json()["existing_exposure"] == "0"


def test_risk_endpoint_persists_audit_record_and_returns_assessment_id():
    assert client.post("/api/v1/portfolio", json={}).status_code == 201
    response = client.post("/api/v1/risk/position-size", json={
        "side": "LONG", "entry_price": "100", "stop_price": "95", "round_trip_fee_bps": "10",
    })
    assert response.status_code == 200
    assert response.json()["assessment_id"]
    assert response.json()["approved_for_simulation"] is False
    history = client.get("/api/v1/risk/assessments")
    assert history.status_code == 200
    records = history.json()["assessments"]
    matching = [item for item in records if item["assessment_id"] == response.json()["assessment_id"]]
    assert len(matching) == 1
    assert matching[0]["decision"] == "INFORMATIONAL_ONLY"



def _open_request(key: str, quantity: str = "0.5") -> OpenPaperPositionRequest:
    return OpenPaperPositionRequest(
        symbol="BTCUSDT", side="LONG", quantity=quantity,
        entry_price="100", stop_price="95", idempotency_key=key,
    )


def test_internal_guard_opens_position_and_exposure_is_used_by_risk_endpoint():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    service = PaperPositionService()
    opened = service.open_position(_open_request("open-position-key-1"))
    assert opened.decision == "OPENED"
    assert opened.status == "OPEN"
    assert opened.notional_usdt == Decimal("50.00000000")
    risk = client.post("/api/v1/risk/position-size", json={
        "side": "LONG", "entry_price": "100", "stop_price": "95",
    })
    assert risk.status_code == 200
    assert Decimal(risk.json()["existing_exposure"]) == Decimal("50.00000000")
    assert Decimal(risk.json()["remaining_exposure_capacity"]) == Decimal("50.00")


def test_internal_guard_rejects_quantity_above_risk_limit():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    service = PaperPositionService()
    with pytest.raises(PositionRiskRejectedError) as error:
        service.open_position(_open_request("too-large-position-key", "1.1"))
    assert error.value.suggested_quantity == Decimal("1.00000000")


def test_open_position_is_idempotent_and_conflicting_reuse_is_rejected():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    service = PaperPositionService()
    first = service.open_position(_open_request("same-open-key-0001", "0.5"))
    second = service.open_position(_open_request("same-open-key-0001", "0.5"))
    assert first.position_id == second.position_id
    assert second.decision == "ALREADY_OPEN"
    with pytest.raises(PositionIdempotencyConflictError):
        service.open_position(_open_request("same-open-key-0001", "0.4"))


def test_close_position_removes_exposure_and_is_idempotent():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    service = PaperPositionService()
    opened = service.open_position(_open_request("open-to-close-key-001", "0.5"))
    close_request = ClosePaperPositionRequest(idempotency_key="close-position-key-01")
    closed = service.close_position(opened.position_id, close_request)
    repeated = service.close_position(opened.position_id, close_request)
    assert closed.status == "CLOSED"
    assert repeated.decision == "ALREADY_CLOSED"
    risk = client.post("/api/v1/risk/position-size", json={
        "side": "LONG", "entry_price": "100", "stop_price": "95",
    })
    assert Decimal(risk.json()["existing_exposure"]) == Decimal("0")


def test_close_rejects_a_different_key_after_position_is_closed():
    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    service = PaperPositionService()
    opened = service.open_position(_open_request("open-close-state-key-01", "0.5"))
    service.close_position(opened.position_id, ClosePaperPositionRequest(
        idempotency_key="first-close-position-key"
    ))
    with pytest.raises(PositionAlreadyClosedError):
        service.close_position(opened.position_id, ClosePaperPositionRequest(
            idempotency_key="second-close-position-key"
        ))


def test_concurrent_position_opens_serialize_risk_capacity():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    barrier = Barrier(2)

    def attempt(key: str):
        service = PaperPositionService()
        barrier.wait()
        try:
            return service.open_position(_open_request(key, "0.6"))
        except PositionRiskRejectedError:
            return "REJECTED"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, ["concurrent-open-key-0001", "concurrent-open-key-0002"]))
    assert sum(result == "REJECTED" for result in results) == 1
    assert sum(getattr(result, "status", None) == "OPEN" for result in results) == 1
    with SessionLocal() as session:
        positions = session.query(PaperPositionModel).filter_by(status="OPEN").all()
        assert len(positions) == 1
        assert positions[0].notional_usdt == Decimal("60.00000000")


def test_open_idempotency_compares_cost_assumptions_and_closed_replay_stays_closed():
    from app.services.paper_position_service import PositionIdempotencyConflictError

    assert client.post("/api/v1/portfolio", json={"initial_balance": "1000"}).status_code == 201
    service = PaperPositionService()
    original = _open_request("same-costs-idempotency-key")
    opened = service.open_position(original)
    with pytest.raises(PositionIdempotencyConflictError):
        service.open_position(OpenPaperPositionRequest(
            symbol="BTCUSDT", side="LONG", quantity="0.5",
            entry_price="100", stop_price="95",
            round_trip_fee_bps="5", idempotency_key="same-costs-idempotency-key",
        ))
    service.close_position(opened.position_id, ClosePaperPositionRequest(
        idempotency_key="close-costs-test-key"
    ))
    replay = service.open_position(original)
    assert replay.status == "CLOSED"
    assert replay.decision == "ALREADY_CLOSED"


def test_internal_guard_requires_portfolio():
    from app.services.paper_position_service import PortfolioMissingForPositionError

    with pytest.raises(PortfolioMissingForPositionError):
        PaperPositionService().open_position(_open_request("requires-portfolio-key"))
