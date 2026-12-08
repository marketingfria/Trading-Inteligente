"""Backward-compatible server database runtime.

Importing this module intentionally creates the default server engine and
SessionLocal. Independent hosts should import create_database_runtime from
app.db.runtime instead.
"""
import os

from app.db.runtime import DatabaseRuntime, _normalize_database_url, create_database_runtime


def _database_url() -> str:
    return _normalize_database_url(
        os.getenv("DATABASE_URL", "sqlite:///./trading_inteligente.db")
    )


# Compatibility runtime for the FastAPI/Uvicorn server adapter.
DATABASE_URL = _database_url()
_default_runtime = create_database_runtime(DATABASE_URL)
engine = _default_runtime.engine
SessionLocal = _default_runtime.session_factory


def persistence_backend() -> str:
    return _default_runtime.backend
