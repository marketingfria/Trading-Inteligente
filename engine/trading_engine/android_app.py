"""Small Android-facing facade for the first local PAPER dashboard slice.

This module deliberately exposes read-only engine status and explicit virtual
wallet setup. It does not start an analysis loop, connect to an exchange, or
create orders, reservations, fills, or positions.
"""
from __future__ import annotations

import json
from pathlib import Path

from trading_engine.local_store import (
    LocalStoreInvariantError,
    SQLitePaperStore,
)
from trading_engine.runtime import TradingEngine
from trading_engine.market_data import fetch_public_ticker_json
from trading_engine.market_data_store import SQLiteMarketDataStore
from trading_engine.market_analysis import evaluate_market_data_readiness
from trading_engine.market_history import fetch_public_ohlcv
from trading_engine.technical_indicators import calculate_technical_indicators
from trading_engine.technical_analysis_store import SQLiteTechnicalAnalysisStore


def _store_path(private_data_dir: str) -> Path:
    return Path(private_data_dir) / "trading-inteligente" / "paper-wallet.sqlite3"


def dashboard_snapshot(private_data_dir: str) -> str:
    """Return a JSON-safe dashboard snapshot without inventing wallet funds."""
    engine = TradingEngine().snapshot()
    store = SQLitePaperStore(_store_path(private_data_dir))
    market_store = SQLiteMarketDataStore(_store_path(private_data_dir))
    market = market_store.snapshot("BTCUSDT")
    analysis = evaluate_market_data_readiness(market)
    technical_store = SQLiteTechnicalAnalysisStore(_store_path(private_data_dir))
    latest_technical_analysis = technical_store.snapshot("BTCUSDT", "1m")
    wallet: dict[str, object]
    try:
        portfolio = store.snapshot()
    except LocalStoreInvariantError:
        wallet = {
            "status": "NOT_INITIALIZED",
            "currency": "USDT",
            "balance": None,
            "ledger_entries": 0,
        }
    else:
        wallet = {
            "status": "READY",
            "currency": portfolio.currency,
            "balance": str(portfolio.ledger_balance),
            "ledger_entries": portfolio.ledger_entries,
        }

    return json.dumps(
        {
            "mode": engine.mode.value,
            "engine_status": engine.status.value,
            "live_trading_enabled": engine.live_trading_enabled,
            "connected": engine.connected,
            "wallet": wallet,
            "market_data_status": market["feed_health"]["status"],
            "market_data": market,
            "analysis_status": analysis["status"],
            "analysis": analysis,
            "technical_analysis": latest_technical_analysis,
            "message": "El motor permanece detenido; esta versión no ejecuta operaciones.",
        },
        separators=(",", ":"),
        sort_keys=True,
    )


def create_paper_wallet(private_data_dir: str, initial_balance: str) -> str:
    """Create the user's explicitly chosen virtual USDT starting balance."""
    store = SQLitePaperStore(_store_path(private_data_dir))
    portfolio = store.create_portfolio(
        initial_balance,
        idempotency_key="android-paper-wallet-initial-0001",
    )
    return json.dumps(
        {
            "status": "READY",
            "currency": portfolio.currency,
            "balance": str(portfolio.ledger_balance),
            "ledger_entries": portfolio.ledger_entries,
        },
        separators=(",", ":"),
        sort_keys=True,
    )


def fetch_and_store_market_ticker(private_data_dir: str, symbol: str = "BTCUSDT") -> str:
    """Fetch one public ticker, persist it, and record durable feed health."""
    market_store = SQLiteMarketDataStore(_store_path(private_data_dir))
    try:
        quote = json.loads(fetch_public_ticker_json(symbol))
        persistence_status = market_store.save_quote(quote)
        snapshot = market_store.snapshot(symbol)
        return json.dumps(
            {
                "status": quote["status"],
                "persistence_status": persistence_status,
                "latest_quote": snapshot["latest_quote"],
                "feed_health": snapshot["feed_health"],
                "message": "Cotización validada y estado local actualizado.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )
    except Exception as exc:
        # Store only the exception class, not raw network text or sensitive data.
        market_store.record_failure(symbol, type(exc).__name__)
        snapshot = market_store.snapshot(symbol)
        return json.dumps(
            {
                "status": "ERROR",
                "persistence_status": "NOT_SAVED",
                "latest_quote": snapshot["latest_quote"],
                "feed_health": snapshot["feed_health"],
                "error_code": type(exc).__name__,
                "message": "No se pudo obtener una cotización válida. Se conserva el último dato guardado.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )


def fetch_and_analyze_market_history(
    private_data_dir: str,
    symbol: str = "BTCUSDT",
    interval: str = "1m",
    limit: int = 100,
) -> str:
    """Fetch closed public candles, calculate indicators, and persist the latest snapshot."""
    store = SQLiteTechnicalAnalysisStore(_store_path(private_data_dir))
    try:
        dataset = fetch_public_ohlcv(symbol=symbol, interval=interval, limit=limit)
        result = calculate_technical_indicators(dataset)
        saved = store.save(result)
        return json.dumps(
            {
                "status": "READY",
                "analysis": saved,
                "message": "Historial público validado; indicadores calculados y guardados localmente.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )
    except Exception as exc:
        previous = store.snapshot(symbol, interval)
        return json.dumps(
            {
                "status": "ERROR",
                "analysis": previous,
                "error_code": type(exc).__name__,
                "message": "No se pudo completar un nuevo análisis. Se conserva el último análisis local válido.",
            },
            separators=(",", ":"),
            sort_keys=True,
        )
