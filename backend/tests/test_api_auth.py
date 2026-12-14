from fastapi.testclient import TestClient
import pytest

from app.main import create_app


VALID_TOKEN = "automated-test-operator-token-with-at-least-32-characters"


def test_health_probe_remains_public_without_operator_token():
    app = create_app(operator_token="")
    with TestClient(app, headers={"Authorization": ""}) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"


def test_api_fails_closed_when_operator_token_is_not_configured():
    app = create_app(operator_token="")
    with TestClient(app, headers={"Authorization": ""}) as client:
        response = client.get("/api/v1/system/status")
        assert response.status_code == 503
        assert response.json()["detail"] == "La autenticación de la API no está configurada."


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer incorrect-token"},
        {"Authorization": "Basic " + VALID_TOKEN},
        {"Authorization": "Bearer"},
    ],
)
def test_api_rejects_missing_or_invalid_bearer_token(headers):
    app = create_app(operator_token=VALID_TOKEN)
    with TestClient(app, headers={"Authorization": ""}) as client:
        response = client.get("/api/v1/system/status", headers=headers)
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"


def test_api_accepts_configured_operator_bearer_token():
    app = create_app(operator_token=VALID_TOKEN)
    with TestClient(app, headers={"Authorization": ""}) as client:
        response = client.get(
            "/api/v1/system/status",
            headers={"Authorization": f"Bearer {VALID_TOKEN}"},
        )
        assert response.status_code == 200


def test_unauthorized_portfolio_write_is_rejected_before_request_validation():
    app = create_app(operator_token=VALID_TOKEN)
    with TestClient(app, headers={"Authorization": ""}) as client:
        response = client.post("/api/v1/portfolio/deposits")
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"


def test_operator_token_must_have_at_least_32_characters():
    with pytest.raises(ValueError, match="al menos 32 caracteres"):
        create_app(operator_token="too-short")


def test_api_documentation_is_disabled_by_default():
    app = create_app(operator_token=VALID_TOKEN)
    with TestClient(app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_api_documentation_can_be_enabled_explicitly_for_development():
    app = create_app(operator_token=VALID_TOKEN, api_docs_enabled=True)
    with TestClient(app) as client:
        assert client.get("/docs").status_code == 200
        assert client.get("/redoc").status_code == 200
        assert client.get("/openapi.json").status_code == 200


def test_api_documentation_environment_flag_rejects_invalid_values(monkeypatch):
    monkeypatch.setenv("API_DOCS_ENABLED", "sometimes")
    with pytest.raises(ValueError, match="API_DOCS_ENABLED"):
        create_app(operator_token=VALID_TOKEN)
