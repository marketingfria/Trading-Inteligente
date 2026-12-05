from fastapi import FastAPI, HTTPException, status

from app.schemas.portfolio import (
    CreatePortfolioRequest,
    LedgerMovementRequest,
    PortfolioResponse,
)
from app.schemas.reconciliation import ReconciliationResponse
from app.schemas.risk import RiskAssessmentHistoryResponse, RiskCheckRequest, RiskCheckResponse
from app.schemas.system import SystemStatus
from app.services.portfolio_service import (
    IdempotencyConflictError,
    InsufficientBalanceError,
    PortfolioAlreadyExistsError,
    PortfolioNotFoundError,
    portfolio_service,
)
from app.services.risk_service import PortfolioMissingForRiskError, risk_assessment_service
from app.services.system_service import get_system_status

app = FastAPI(
    title="Trading Inteligente API",
    version="0.6.0",
    description=(
        "API inicial de Trading Inteligente. Incluye cartera virtual persistente, "
        "movimientos contables idempotentes, conciliación de cartera y cálculo informativo de riesgo; "
        "no envía órdenes ni opera con dinero real."
    ),
)


@app.get("/health", tags=["Sistema"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": "trading-inteligente"}


@app.get("/api/v1/system/status", response_model=SystemStatus, tags=["Sistema"])
def system_status() -> SystemStatus:
    return get_system_status()


@app.post(
    "/api/v1/portfolio",
    response_model=PortfolioResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Cartera virtual"],
)
def create_portfolio(request: CreatePortfolioRequest) -> PortfolioResponse:
    try:
        return portfolio_service.create(request)
    except PortfolioAlreadyExistsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ya existe una cartera virtual en esta instancia.",
        )


@app.get(
    "/api/v1/portfolio",
    response_model=PortfolioResponse,
    tags=["Cartera virtual"],
)
def get_portfolio() -> PortfolioResponse:
    try:
        return portfolio_service.get()
    except PortfolioNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Todavía no se ha creado una cartera virtual.",
        )


@app.post(
    "/api/v1/portfolio/deposits",
    response_model=PortfolioResponse,
    tags=["Cartera virtual"],
)
def deposit_to_portfolio(request: LedgerMovementRequest) -> PortfolioResponse:
    try:
        return portfolio_service.deposit(request)
    except PortfolioNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No existe una cartera virtual.")
    except IdempotencyConflictError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="La clave de idempotencia ya se utilizó con otros datos.")


@app.post(
    "/api/v1/portfolio/withdrawals",
    response_model=PortfolioResponse,
    tags=["Cartera virtual"],
)
def withdraw_from_portfolio(request: LedgerMovementRequest) -> PortfolioResponse:
    try:
        return portfolio_service.withdraw(request)
    except PortfolioNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No existe una cartera virtual.")
    except InsufficientBalanceError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Saldo virtual insuficiente.")
    except IdempotencyConflictError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="La clave de idempotencia ya se utilizó con otros datos.")


@app.get(
    "/api/v1/portfolio/reconciliation",
    response_model=ReconciliationResponse,
    tags=["Cartera virtual"],
)
def reconcile_portfolio() -> ReconciliationResponse:
    try:
        return portfolio_service.reconcile()
    except PortfolioNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Todavía no se ha creado una cartera virtual.",
        )


@app.post(
    "/api/v1/risk/position-size",
    response_model=RiskCheckResponse,
    tags=["Gestión de riesgo"],
)
def risk_position_size(request: RiskCheckRequest) -> RiskCheckResponse:
    try:
        return risk_assessment_service.assess(request)
    except PortfolioMissingForRiskError:
        raise HTTPException(status_code=404, detail="Primero debes crear la cartera virtual.")
    except Exception as exc:
        raise HTTPException(status_code=503, detail="No se pudo guardar la auditoría de riesgo.") from exc


@app.get(
    "/api/v1/risk/assessments",
    response_model=RiskAssessmentHistoryResponse,
    tags=["Gestión de riesgo"],
)
def risk_assessment_history() -> RiskAssessmentHistoryResponse:
    return risk_assessment_service.history()
