from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_endpoint() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_system_starts_stopped_in_paper_mode() -> None:
    response = client.get("/api/v1/system/status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "STOPPED"
    assert payload["mode"] == "PAPER"
    assert payload["live_trading_enabled"] is False
    assert payload["engine_connected"] is False
