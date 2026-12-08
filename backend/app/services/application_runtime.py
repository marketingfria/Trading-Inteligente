"""Shared application service graph, independent of the HTTP adapter.

The host owns database creation and lifecycle. Every stateful service receives
the host-owned session factory explicitly; this module never imports or creates
the compatibility SessionLocal runtime.
"""
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from app.services.paper_runtime import PaperServiceRuntime, create_paper_service_runtime
from app.services.portfolio_service import PortfolioService
from app.services.risk_service import RiskAssessmentService


@dataclass(frozen=True)
class TradingApplicationRuntime:
    """Services owned by one host instance and one persistence factory."""

    session_factory: sessionmaker[Session]
    portfolio: PortfolioService
    risk: RiskAssessmentService
    paper: PaperServiceRuntime

    @property
    def market_data(self):
        return self.paper.market_data


def create_application_runtime(
    session_factory: sessionmaker[Session],
) -> TradingApplicationRuntime:
    """Compose portfolio, risk and PAPER services without creating a database.

    The host owns database creation and lifecycle. This function never reads
    environment variables, creates an engine, or starts background tasks.
    """
    if session_factory is None:
        raise ValueError("Se requiere una fábrica de sesiones para el runtime.")

    return TradingApplicationRuntime(
        session_factory=session_factory,
        portfolio=PortfolioService(session_factory),
        risk=RiskAssessmentService(session_factory),
        paper=create_paper_service_runtime(session_factory),
    )
