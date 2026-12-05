from fastapi import FastAPI

from app.schemas.system import SystemStatus
from app.services.system_service import get_system_status

app = FastAPI(
    title="Trading Inteligente API",
    version="0.1.0",
    description=(
        "API inicial de Trading Inteligente. Esta versión solo expone "
        "estado y salud; no envía órdenes ni opera con dinero real."
    ),
)


@app.get("/health", tags=["Sistema"])
def health() -> dict[str, str]:
    return {"status": "ok", "service": "trading-inteligente"}


@app.get("/api/v1/system/status", response_model=SystemStatus, tags=["Sistema"])
def system_status() -> SystemStatus:
    return get_system_status()
