from decimal import Decimal

from app.db.base import Base
from app.db.session import create_database_runtime
from app.schemas.portfolio import CreatePortfolioRequest
from app.services.portfolio_service import PortfolioService


def test_portfolio_service_uses_isolated_sqlite_runtime(tmp_path):
    database_path = tmp_path / "portfolio-runtime.sqlite3"
    runtime = create_database_runtime(f"sqlite:///{database_path}")
    try:
        Base.metadata.create_all(bind=runtime.engine)
        service = PortfolioService(runtime.session_factory)

        portfolio = service.create(
            CreatePortfolioRequest(initial_balance=Decimal("250.00"))
        )

        assert portfolio.persistence == "SQLITE_LOCAL"
        assert portfolio.ledger_balance == Decimal("250.00")
        assert portfolio.available_balance == Decimal("250.00")
        assert service.reconcile().status == "CONSISTENT"
    finally:
        runtime.dispose()
