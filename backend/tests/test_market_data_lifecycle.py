import asyncio

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


class HangingSocket:
    async def recv(self):
        await asyncio.Future()


class FakeConnection:
    async def __aenter__(self):
        return HangingSocket()

    async def __aexit__(self, exc_type, exc, tb):
        return False


def test_market_feed_is_disabled_by_default_and_reports_inactive():
    application = create_app(market_data_enabled=False, market_data_symbols=["BTCUSDT"])
    with TestClient(application) as client:
        response = client.get("/api/v1/market-data/status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["enabled"] is False
    assert payload["configured"] is False
    assert payload["feed_active"] is False
    assert payload["connected"] is False
    assert payload["symbols"] == ["BTCUSDT"]
    assert payload["received_messages"] == 0


def test_enabled_feed_starts_with_injected_connector_and_stops_cleanly():
    connector_calls = []

    def connector(url, **kwargs):
        connector_calls.append((url, kwargs))
        return FakeConnection()

    application = create_app(
        market_data_enabled=True,
        market_data_symbols=["btcusdt"],
        market_data_connect_factory=connector,
    )
    with TestClient(application) as client:
        response = client.get("/api/v1/market-data/status")
        assert response.status_code == 200
        payload = response.json()
        assert payload["enabled"] is True
        assert payload["configured"] is True
        assert payload["symbols"] == ["BTCUSDT"]
        assert payload["feed_active"] is True
        assert connector_calls
        assert connector_calls[0][0].endswith("btcusdt@ticker")

    assert application.state.market_feed_stop.is_set()
    assert application.state.market_feed_task.done()
    assert application.state.market_feed.connected is False


def test_enabled_feed_requires_at_least_one_symbol():
    application = create_app(market_data_enabled=True, market_data_symbols=[])
    with pytest.raises(ValueError, match="requiere MARKET_DATA_SYMBOLS"):
        with TestClient(application):
            pass


def test_market_data_health_endpoint_reports_disabled_without_authorizing_execution():
    application = create_app(market_data_enabled=False, market_data_symbols=["BTCUSDT"])
    with TestClient(application) as client:
        response = client.get("/api/v1/market-data/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "DISABLED"
    assert payload["symbols"][0]["status"] == "DISABLED"
    assert payload["execution_authorized"] is False
