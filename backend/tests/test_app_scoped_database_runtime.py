from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.base import Base
from app.db.session import create_database_runtime
from app.main import create_app


def test_api_uses_application_scoped_sqlite_runtime(tmp_path):
    database_path = tmp_path / "app-scoped.sqlite3"
    runtime = create_database_runtime(f"sqlite:///{database_path}")
    Base.metadata.create_all(bind=runtime.engine)
    token = "test-operator-token-with-at-least-32-characters"
    application = create_app(
        session_factory=runtime.session_factory,
        operator_token=token,
        market_data_enabled=False,
    )
    headers = {"Authorization": f"Bearer {token}"}

    try:
        with TestClient(application) as client:
            created = client.post("/api/v1/portfolio", json={"initial_balance": "375.00"}, headers=headers)
            assert created.status_code == 201
            assert Decimal(created.json()["available_balance"]) == Decimal("375.00")
            assert created.json()["persistence"] == "SQLITE_LOCAL"

            loaded = client.get("/api/v1/portfolio", headers=headers)
            assert loaded.status_code == 200
            assert Decimal(loaded.json()["ledger_balance"]) == Decimal("375.00")
    finally:
        runtime.dispose()
