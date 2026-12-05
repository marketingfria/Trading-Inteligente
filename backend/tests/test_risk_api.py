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


def test_long_with_stop_above_entry_is_rejected():
    with pytest.raises(ValidationError):
        RiskCheckRequest(
            side="LONG",
            equity=Decimal("1000"),
            entry_price=Decimal("100"),
            stop_price=Decimal("101"),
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
        },
    )
    assert response.status_code == 200
    assert response.json()["approved_for_simulation"] is False
    assert response.json()["leverage_allowed"] is False
