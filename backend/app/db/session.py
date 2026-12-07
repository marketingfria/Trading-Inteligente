import os
from dataclasses import dataclass

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base  # noqa: F401
from app.db import models  # noqa: F401


def _normalize_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql://") and "+psycopg" not in url:
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


def _database_url() -> str:
    return _normalize_database_url(
        os.getenv("DATABASE_URL", "sqlite:///./trading_inteligente.db")
    )


@dataclass(frozen=True)
class DatabaseRuntime:
    """A database engine and session factory owned by one application runtime."""

    engine: Engine
    session_factory: sessionmaker[Session]

    @property
    def backend(self) -> str:
        return "POSTGRESQL" if self.engine.dialect.name == "postgresql" else "SQLITE_LOCAL"

    def dispose(self) -> None:
        self.engine.dispose()


def create_database_runtime(database_url: str) -> DatabaseRuntime:
    """Create an isolated persistence runtime for Android, tests, or a server host.

    Android callers should pass an absolute app-private SQLite URL. The function
    intentionally does not read environment variables or create global state.
    """
    if not isinstance(database_url, str) or not database_url.strip():
        raise ValueError("Se requiere una URL de base de datos no vacía.")

    normalized_url = _normalize_database_url(database_url.strip())
    engine_options = {"pool_pre_ping": True}
    if normalized_url.startswith("sqlite"):
        engine_options["connect_args"] = {"check_same_thread": False}

    database_engine = create_engine(normalized_url, **engine_options)
    factory = sessionmaker(
        bind=database_engine,
        autoflush=False,
        expire_on_commit=False,
    )
    return DatabaseRuntime(engine=database_engine, session_factory=factory)


# Backward-compatible server/default runtime. Mobile hosts should construct and
# own a separate DatabaseRuntime and inject its session_factory into services.
DATABASE_URL = _database_url()
_default_runtime = create_database_runtime(DATABASE_URL)
engine = _default_runtime.engine
SessionLocal = _default_runtime.session_factory


def persistence_backend() -> str:
    return _default_runtime.backend
