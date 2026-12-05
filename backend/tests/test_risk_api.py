from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.risk import RiskCheckRequest
from app.services.risk_service import calculate_position_size


def test_position_size_obeys_risk_and_exposure_caps():
    request = RiskCheckRequest(
        side="LONG",
        equity=Decimal("1000"),
        entry_price=Decimal("100"),
        stop_price=Decimal("95"),
    )
    result = calculate_position_size(request)
    assert result.max_risk_amount == Decimal("10.00")
    assert result.max_position_notional == Decimal("100.00")
    assert result.suggested_quantity == Decimal("1.00000000")
    assert result.estimated_notional == Decimal("100.00")
    assert result.estimated_total_loss == Decimal("5.00")
    assert result.approved_for_simulation is False
    assert result.leverage_allowed is False


def test_short_position_uses_stop_above_entry():
    request = RiskCheckRequest(
        side="SHORT",
        equity=Decimal("2000"),
        entry_price=Decimal("100"),
        stop_price=Decimal("105"),
    )
    result = calculate_position_size(request)
    assert result.max_risk_amount == Decimal("20.00")
    assert result.suggested_quantity == Decimal("2.00000000")


def test_costs_reduce_quantity_and_are_included_in_risk_budget():
    request = RiskCheckRequest(
        side="LONG",
        equity=Decimal("1000"),
        entry_price=Decimal("100"),
        stop_price=Decimal("90"),
        round_trip_fee_bps=Decimal("10"),
        round_trip_spread_bps=Decimal("5"),
        round_trip_slippage_bps=Decimal("5"),
    )
    result = calculate_position_size(request)
    assert result.estimated_cost_per_unit == Decimal("0.200")
    assert result.suggested_quantity == Decimal("0.98039215")
    assert result.estimated_total_loss <= result.max_risk_amount


def test_existing_exposure_reduces_remaining_capacity():
    request = RiskCheckRequest(
        side="LONG",
        equity=Decimal("1000"),
        entry_price=Decimal("100"),
        stop_price=Decimal("95"),
        existing_exposure=Decimal("60"),
    )
    result = calculate_position_size(request)
    assert result.remaining_exposure_capacity == Decimal("40.00")
    assert result.max_quantity_by_exposure == Decimal("0.40000000")
    assert result.suggested_quantity == Decimal("0.40000000")


def test_existing_exposure_at_or_above_limit_blocks_suggested_quantity():
    request = RiskCheckRequest(
        side="LONG",
        equity=Decimal("1000"),
        entry_price=Decimal("100"),
        stop_price=Decimal("95"),
        existing_exposure=Decimal("100"),
    )
    result = calculate_position_size(request)
    assert result.suggested_quantity == Decimal("0E-8")
    assert result.remaining_exposure_capacity == Decimal("0")


def test_long_with_stop_above_entry_is_rejected():
    with pytest.raises(ValidationError):
        RiskCheckRequest(
            side="LONG",
            equity=Decimal("1000"),
            entry_price=Decimal("100"),
            stop_price=Decimal("101"),
        )


def test_negative_or_excessive_cost_inputs_are_rejected():
    with pytest.raises(ValidationError):
        RiskCheckRequest(
            side="LONG", equity="1000", entry_price="100", stop_price="95",
            round_trip_fee_bps="-1",
        )


def test_risk_endpoint_is_informative_and_never_approves_execution():
    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app)
    response = client.post(
        "/api/v1/risk/position-size",
        json={
            "side": "LONG",
            "equity": "1000",
            "entry_price": "100",
            "stop_price": "95",
            "round_trip_fee_bps": "10",
            "existing_exposure": "25",
        },
    )
    assert response.status_code == 200
    assert response.json()["approved_for_simulation"] is False
    assert response.json()["leverage_allowed"] is False
    assert response.json()["existing_exposure"] == "25"


def test_risk_endpoint_persists_audit_record_and_returns_assessment_id():
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    response = client.post("/api/v1/risk/position-size", json={
        "side": "LONG", "equity": "1000", "entry_price": "100", "stop_price": "95",
        "round_trip_fee_bps": "10", "existing_exposure": "25",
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
