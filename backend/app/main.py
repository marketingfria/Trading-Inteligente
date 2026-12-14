import asyncio
import hmac
import os
from pathlib import Path
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse

from app.db.session import SessionLocal
from sqlalchemy.orm import Session, sessionmaker
from app.schemas.portfolio import (
    CreatePortfolioRequest,
    LedgerMovementRequest,
    PortfolioResponse,
)
from app.schemas.reconciliation import ReconciliationResponse
from app.schemas.risk import RiskAssessmentHistoryResponse, RiskCheckRequest, RiskCheckResponse
from app.schemas.system import SystemStatus
from app.services.binance_ticker_stream import BinanceTickerStream
from app.services.authenticated_backtest_service import AuthenticatedBacktestService
from app.services.market_data_service import MarketDataService
from app.services.market_data_health_service import MarketDataHealthService
from app.services.application_runtime import create_application_runtime
from app.adapters.domain_contracts import ledger_movement_to_domain, risk_check_to_domain, virtual_portfolio_to_domain
from app.services.portfolio_service import (
    IdempotencyConflictError,
    InsufficientBalanceError,
    PortfolioAlreadyExistsError,
    PortfolioLedgerInvariantError,
    PortfolioNotFoundError,
    PortfolioReservationInvariantError,
    PortfolioService,
)
from app.services.risk_service import PortfolioMissingForRiskError, RiskAssessmentService
from app.services.system_service import get_system_status
from trading_engine.trusted_keys import SQLiteTrustedKeyStore, TrustedKeyStoreError
from trading_engine.replay_protection import SQLiteReplayProtectionStore


def _env_enabled() -> bool:
    value = os.getenv("MARKET_DATA_ENABLED", "false").strip().lower()
    if value not in {"true", "false", "1", "0", "yes", "no"}:
        raise ValueError("MARKET_DATA_ENABLED debe ser true o false.")
    return value in {"true", "1", "yes"}


def _env_api_docs_enabled() -> bool:
    value = os.getenv("API_DOCS_ENABLED", "false").strip().lower()
    if value not in {"true", "false", "1", "0", "yes", "no"}:
        raise ValueError("API_DOCS_ENABLED debe ser true o false.")
    return value in {"true", "1", "yes"}


def _env_symbols() -> list[str]:
    return [
        item.strip().upper()
        for item in os.getenv("MARKET_DATA_SYMBOLS", "").split(",")
        if item.strip()
    ]


def _api_operator_token(value: str | None = None) -> str | None:
    configured = value if value is not None else os.getenv("API_OPERATOR_TOKEN")
    if configured is None or not str(configured).strip():
        return None
    token = str(configured).strip()
    if len(token) < 32:
        raise ValueError("API_OPERATOR_TOKEN debe tener al menos 32 caracteres.")
    return token


def _trusted_keys_path(value: str | Path | None = None) -> Path | None:
    configured = value if value is not None else os.getenv("TRUSTED_SOURCE_KEYS_DB_PATH")
    if configured is None or not str(configured).strip():
        return None
    path = Path(configured).expanduser()
    if not path.is_absolute():
        raise ValueError("TRUSTED_SOURCE_KEYS_DB_PATH debe ser una ruta absoluta.")
    if str(path) == ":memory:":
        raise ValueError("El almacén de claves confiables debe ser persistente.")
    return path


def _authenticated_replay_path(value: str | Path | None = None) -> Path | None:
    configured = value if value is not None else os.getenv("AUTHENTICATED_BACKTEST_REPLAY_DB_PATH")
    if configured is None or not str(configured).strip():
        return None
    path = Path(configured).expanduser()
    if not path.is_absolute():
        raise ValueError("AUTHENTICATED_BACKTEST_REPLAY_DB_PATH debe ser una ruta absoluta.")
    return path


def create_app(
    *,
    market_data_enabled: bool | None = None,
    market_data_symbols: list[str] | None = None,
    session_factory: sessionmaker[Session] = SessionLocal,
    market_data_session_factory=None,
    market_data_connect_factory=None,
    trusted_source_keys_database_path: str | Path | None = None,
    authenticated_backtest_replay_database_path: str | Path | None = None,
    operator_token: str | None = None,
    api_docs_enabled: bool | None = None,
) -> FastAPI:
    if market_data_session_factory is not None:
        session_factory = market_data_session_factory
    api_operator_token = _api_operator_token(operator_token)
    trusted_keys_path = _trusted_keys_path(trusted_source_keys_database_path)
    replay_path = _authenticated_replay_path(authenticated_backtest_replay_database_path)
    if trusted_keys_path is not None and replay_path is not None:
        if trusted_keys_path.resolve() == replay_path.resolve():
            raise ValueError("El registro de claves y el registro anti-replay deben usar archivos separados.")
    enabled = _env_enabled() if market_data_enabled is None else market_data_enabled
    docs_enabled = _env_api_docs_enabled() if api_docs_enabled is None else api_docs_enabled
    symbols = _env_symbols() if market_data_symbols is None else [
        item.strip().upper() for item in market_data_symbols if item.strip()
    ]

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        application.state.market_feed = None
        application.state.market_feed_task = None
        application.state.market_feed_stop = None
        application.state.market_data_service = None
        application.state.trusted_source_key_store = (
            SQLiteTrustedKeyStore(trusted_keys_path) if trusted_keys_path is not None else None
        )
        application.state.authenticated_backtest_service = None
        if trusted_keys_path is not None and replay_path is not None:
            replay_store = SQLiteReplayProtectionStore(replay_path)
            application.state.authenticated_backtest_service = AuthenticatedBacktestService(
                trusted_key_store=application.state.trusted_source_key_store,
                replay_protection_store=replay_store,
            )
            application.state.authenticated_replay_protection_store = replay_store
        else:
            application.state.authenticated_replay_protection_store = None
        if enabled:
            if not symbols:
                raise ValueError(
                    "MARKET_DATA_ENABLED=true requiere MARKET_DATA_SYMBOLS con al menos un símbolo."
                )
            market_data = application.state.runtime.market_data
            application.state.market_data_service = market_data
            stream = BinanceTickerStream(
                symbols=symbols,
                market_data=market_data,
                connect_factory=market_data_connect_factory,
            )
            stop_event = asyncio.Event()
            application.state.market_feed = stream
            application.state.market_feed_stop = stop_event
            application.state.market_feed_task = asyncio.create_task(
                stream.run_forever(stop_event), name="binance-ticker-stream"
            )
        try:
            yield
        finally:
            stop_event = application.state.market_feed_stop
            task = application.state.market_feed_task
            if stop_event is not None:
                stop_event.set()
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    application = FastAPI(
        title="Trading Inteligente API",
        version="0.7.0",
        description=(
            "API de Trading Inteligente. Incluye cartera virtual, auditoría de riesgo y "
            "datos públicos de mercado opcionales en solo lectura; no envía órdenes ni opera con dinero real."
        ),
        lifespan=lifespan,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    application.state.runtime = create_application_runtime(session_factory)
    application.state.portfolio_service = application.state.runtime.portfolio
    application.state.risk_assessment_service = application.state.runtime.risk
    application.state.paper_services = application.state.runtime.paper
    application.state.market_data_enabled = enabled
    application.state.market_data_symbols = tuple(symbols)
    application.state.market_feed = None
    application.state.market_feed_task = None
    application.state.market_feed_stop = None
    application.state.market_data_service = None
    application.state.trusted_source_key_store = None
    application.state.authenticated_backtest_service = None
    application.state.authenticated_replay_protection_store = None
    application.state.api_auth_configured = api_operator_token is not None

    @application.middleware("http")
    async def require_api_operator(request: Request, call_next):
        # Keep only the liveness probe public. All versioned API routes expose
        # private portfolio, risk, provenance, or operational information.
        if request.url.path.startswith("/api/"):
            if api_operator_token is None:
                return JSONResponse(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    content={"detail": "La autenticación de la API no está configurada."},
                )
            authorization = request.headers.get("Authorization", "")
            scheme, separator, supplied_token = authorization.partition(" ")
            token_matches = False
            if separator and scheme.lower() == "bearer" and supplied_token:
                token_matches = hmac.compare_digest(
                    supplied_token.encode("utf-8"),
                    api_operator_token.encode("utf-8"),
                )
            if not token_matches:
                return JSONResponse(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    content={"detail": "Autenticación requerida."},
                    headers={"WWW-Authenticate": "Bearer"},
                )
        return await call_next(request)

    @application.get("/health", tags=["Sistema"])
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "trading-inteligente"}

    @application.get("/api/v1/system/status", response_model=SystemStatus, tags=["Sistema"])
    def system_status() -> SystemStatus:
        return get_system_status()

    @application.get("/api/v1/source-provenance/status", tags=["Procedencia de datos"])
    def source_provenance_status(request: Request) -> dict:
        store = request.app.state.trusted_source_key_store
        if store is None:
            return {
                "configured": False,
                "trust_store": "DISABLED",
                "active_trusted_keys": 0,
                "authenticated_ingestion_available": False,
                "authenticated_backtest_service_available": False,
            }
        try:
            active_keys = store.load_active_public_keys()
        except TrustedKeyStoreError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="El almacén de claves confiables no está disponible.",
            ) from exc
        return {
            "configured": True,
            "trust_store": "READY" if active_keys else "EMPTY",
            "active_trusted_keys": len(active_keys),
            "authenticated_ingestion_available": False,
            "authenticated_backtest_service_available": request.app.state.authenticated_backtest_service is not None and bool(active_keys),
        }

    @application.get("/api/v1/market-data/status", tags=["Datos de mercado"])
    def market_data_status(request: Request) -> dict:
        stream = request.app.state.market_feed
        task = request.app.state.market_feed_task
        if stream is None:
            return {
                "enabled": False,
                "configured": False,
                "feed_active": False,
                "connected": False,
                "symbols": list(request.app.state.market_data_symbols),
                "received_messages": 0,
                "accepted_quotes": 0,
                "rejected_messages": 0,
                "reconnects": 0,
                "last_message_at": None,
                "last_message_at_by_symbol": {},
                "last_error": None,
            }
        feed = stream.status()
        return {
            "enabled": True,
            "configured": True,
            "feed_active": task is not None and not task.done(),
            "connected": feed.connected,
            "symbols": list(feed.subscribed_symbols),
            "received_messages": feed.received_messages,
            "accepted_quotes": feed.accepted_quotes,
            "rejected_messages": feed.rejected_messages,
            "reconnects": feed.reconnects,
            "last_message_at": feed.last_message_at,
            "last_message_at_by_symbol": {
                symbol: timestamp.isoformat()
                for symbol, timestamp in feed.last_message_at_by_symbol.items()
            },
            "last_error": feed.last_error,
        }

    @application.get("/api/v1/market-data/health", tags=["Datos de mercado"])
    def market_data_health(request: Request) -> dict:
        enabled_now = request.app.state.market_data_enabled
        symbols_now = request.app.state.market_data_symbols
        if not enabled_now:
            # inspect() never queries its source when disabled; avoid constructing
            # a database-backed service or opening a DB dependency on this path.
            return MarketDataHealthService(None).inspect(
                symbols_now, enabled=False, connected=False, feed_active=False
            )
        stream = request.app.state.market_feed
        task = request.app.state.market_feed_task
        service = MarketDataHealthService(request.app.state.market_data_service)
        feed_status = stream.status() if stream is not None else None
        return service.inspect(
            symbols_now,
            enabled=True,
            connected=bool(feed_status and feed_status.connected),
            feed_active=task is not None and not task.done(),
            last_message_at=feed_status.last_message_at if feed_status else None,
            last_message_at_by_symbol=(
                feed_status.last_message_at_by_symbol if feed_status else {}
            ),
        )

    @application.post(
        "/api/v1/portfolio",
        response_model=PortfolioResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["Cartera virtual"],
    )
    def create_portfolio(request: CreatePortfolioRequest, http_request: Request) -> PortfolioResponse:
        try:
            return http_request.app.state.portfolio_service.create(virtual_portfolio_to_domain(request))
        except PortfolioAlreadyExistsError:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Ya existe una cartera virtual en esta instancia.",
            )

    @application.get("/api/v1/portfolio", response_model=PortfolioResponse, tags=["Cartera virtual"])
    def get_portfolio(http_request: Request) -> PortfolioResponse:
        try:
            return http_request.app.state.portfolio_service.get()
        except PortfolioNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Todavía no se ha creado una cartera virtual.",
            )
        except PortfolioReservationInvariantError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="La cartera contiene reservas incompatibles; consulta la conciliación.",
            ) from exc

    @application.post("/api/v1/portfolio/deposits", response_model=PortfolioResponse, tags=["Cartera virtual"])
    def deposit_to_portfolio(request: LedgerMovementRequest, http_request: Request) -> PortfolioResponse:
        try:
            return http_request.app.state.portfolio_service.deposit(ledger_movement_to_domain(request))
        except PortfolioNotFoundError:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No existe una cartera virtual.")
        except IdempotencyConflictError:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="La clave de idempotencia ya se utilizó con otros datos.")
        except (PortfolioLedgerInvariantError, PortfolioReservationInvariantError) as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="La cartera presenta inconsistencias contables o de reservas; no se modificó el saldo.",
            ) from exc

    @application.post("/api/v1/portfolio/withdrawals", response_model=PortfolioResponse, tags=["Cartera virtual"])
    def withdraw_from_portfolio(request: LedgerMovementRequest, http_request: Request) -> PortfolioResponse:
        try:
            return http_request.app.state.portfolio_service.withdraw(ledger_movement_to_domain(request))
        except PortfolioNotFoundError:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No existe una cartera virtual.")
        except InsufficientBalanceError:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Saldo virtual insuficiente.")
        except IdempotencyConflictError:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="La clave de idempotencia ya se utilizó con otros datos.")
        except (PortfolioLedgerInvariantError, PortfolioReservationInvariantError) as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="La cartera presenta inconsistencias contables o de reservas; no se modificó el saldo.",
            ) from exc

    @application.get(
        "/api/v1/portfolio/reconciliation",
        response_model=ReconciliationResponse,
        tags=["Cartera virtual"],
    )
    def reconcile_portfolio(http_request: Request) -> ReconciliationResponse:
        try:
            return http_request.app.state.portfolio_service.reconcile()
        except PortfolioNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Todavía no se ha creado una cartera virtual.",
            )

    @application.post(
        "/api/v1/risk/position-size",
        response_model=RiskCheckResponse,
        tags=["Gestión de riesgo"],
    )
    def risk_position_size(request: RiskCheckRequest, http_request: Request) -> RiskCheckResponse:
        try:
            return http_request.app.state.risk_assessment_service.assess(risk_check_to_domain(request))
        except PortfolioMissingForRiskError:
            raise HTTPException(status_code=404, detail="Primero debes crear la cartera virtual.")
        except Exception as exc:
            raise HTTPException(status_code=503, detail="No se pudo guardar la auditoría de riesgo.") from exc

    @application.get(
        "/api/v1/risk/assessments",
        response_model=RiskAssessmentHistoryResponse,
        tags=["Gestión de riesgo"],
    )
    def risk_assessment_history(http_request: Request) -> RiskAssessmentHistoryResponse:
        return http_request.app.state.risk_assessment_service.history()

    return application


app = create_app()
