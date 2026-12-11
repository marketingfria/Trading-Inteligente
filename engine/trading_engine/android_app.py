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


def _store_path(private_data_dir: str) -> Path:
    return Path(private_data_dir) / "trading-inteligente" / "paper-wallet.sqlite3"


def dashboard_snapshot(private_data_dir: str) -> str:
    """Return a JSON-safe dashboard snapshot without inventing wallet funds."""
    engine = TradingEngine().snapshot()
    store = SQLitePaperStore(_store_path(private_data_dir))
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
            "market_data_status": "NOT_CONNECTED",
            "analysis_status": "INACTIVE",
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
