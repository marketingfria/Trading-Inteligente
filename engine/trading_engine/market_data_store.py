"""Persistent latest public market quote and feed-health state for Android PAPER.

Only validated one-shot snapshots are stored. The table intentionally keeps the
latest accepted quote per provider/symbol instead of unbounded history; older
or duplicate source events never replace it.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3
from typing import Any

from trading_engine.android_database import connect_local_database
from trading_engine.local_store import canonical_decimal

_SYMBOL = re.compile(r"^[A-Z0-9]{5,20}$")
_PROVIDER = "BINANCE_SPOT"


class MarketDataStoreError(RuntimeError):
    """Raised when persisted market data is malformed or inconsistent."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _normalize_timestamp(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise MarketDataStoreError(f"Timestamp {field} ausente.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise MarketDataStoreError(f"Timestamp {field} inválido.") from exc
    if parsed.tzinfo is None:
        raise MarketDataStoreError(f"Timestamp {field} debe incluir zona horaria.")
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _validate_quote(quote: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(quote, dict):
        raise MarketDataStoreError("La cotización debe ser un objeto.")
    provider = quote.get("provider")
    symbol = quote.get("symbol")
    if provider != _PROVIDER or not isinstance(symbol, str) or _SYMBOL.fullmatch(symbol) is None:
        raise MarketDataStoreError("Proveedor o símbolo de mercado no admitido.")
    if quote.get("status") != "FRESH":
        raise MarketDataStoreError("Solo se pueden guardar cotizaciones FRESH.")
    try:
        bid = canonical_decimal(quote["bid"])
        ask = canonical_decimal(quote["ask"])
        last = canonical_decimal(quote["last"])
    except (KeyError, TypeError, ValueError) as exc:
        raise MarketDataStoreError("Los precios de la cotización no son válidos.") from exc
    from decimal import Decimal
    if min(Decimal(bid), Decimal(ask), Decimal(last)) <= 0 or Decimal(bid) > Decimal(ask):
        raise MarketDataStoreError("Los precios deben ser positivos y bid no puede superar ask.")
    age_ms = quote.get("age_ms")
    if isinstance(age_ms, bool) or not isinstance(age_ms, int) or age_ms < 0 or age_ms > 15000:
        raise MarketDataStoreError("La antigüedad de la cotización no es válida.")
    source_at = _normalize_timestamp(quote.get("source_event_at"), "source_event_at")
    received_at = _normalize_timestamp(quote.get("received_at"), "received_at")
    source_dt = datetime.fromisoformat(source_at.replace("Z", "+00:00"))
    received_dt = datetime.fromisoformat(received_at.replace("Z", "+00:00"))
    source_delta_ms = int((received_dt - source_dt).total_seconds() * 1000)
    if source_delta_ms < -3000:
        raise MarketDataStoreError("La cotización tiene una fecha futura fuera del margen permitido.")
    if source_delta_ms > 15000:
        raise MarketDataStoreError("La cotización está obsoleta y no puede guardarse.")
    if max(0, source_delta_ms) != age_ms:
        raise MarketDataStoreError("La antigüedad declarada no coincide con los timestamps.")
    return {
        "provider": provider,
        "symbol": symbol,
        "bid": bid,
        "ask": ask,
        "last": last,
        "source_event_at": source_at,
        "received_at": received_at,
        "age_ms": age_ms,
        "status": "FRESH",
    }


class SQLiteMarketDataStore:
    """Stores one latest accepted quote and a durable feed-health projection."""

    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)

    def _connect(self) -> sqlite3.Connection:
        return connect_local_database(self.database_path, timeout_seconds=15.0)

    def save_quote(self, quote: dict[str, Any]) -> str:
        item = _validate_quote(quote)
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT source_event_at FROM market_quote_latest WHERE provider=? AND symbol=?",
                (item["provider"], item["symbol"]),
            ).fetchone()
            if existing is not None:
                if item["source_event_at"] == existing["source_event_at"]:
                    connection.rollback()
                    return "DUPLICATE"
                if item["source_event_at"] < existing["source_event_at"]:
                    connection.rollback()
                    return "OUT_OF_ORDER"
            connection.execute(
                """INSERT INTO market_quote_latest
                    (provider, symbol, bid, ask, last, source_event_at, received_at, age_ms, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'FRESH')
                   ON CONFLICT(provider, symbol) DO UPDATE SET
                    bid=excluded.bid, ask=excluded.ask, last=excluded.last,
                    source_event_at=excluded.source_event_at,
                    received_at=excluded.received_at, age_ms=excluded.age_ms, status='FRESH'""",
                (
                    item["provider"], item["symbol"], item["bid"], item["ask"],
                    item["last"], item["source_event_at"], item["received_at"], item["age_ms"],
                ),
            )
            connection.execute(
                """INSERT INTO market_feed_health
                    (provider, symbol, status, last_success_at, last_error_at,
                     last_error_code, consecutive_errors, updated_at)
                   VALUES (?, ?, 'FRESH', ?, NULL, NULL, 0, ?)
                   ON CONFLICT(provider, symbol) DO UPDATE SET
                    status='FRESH', last_success_at=excluded.last_success_at,
                    last_error_code=NULL, consecutive_errors=0, updated_at=excluded.updated_at""",
                (item["provider"], item["symbol"], item["received_at"], _utc_now()),
            )
            connection.commit()
            return "SAVED"
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def record_failure(self, symbol: str, error_code: str = "MARKET_DATA_ERROR") -> None:
        if not isinstance(symbol, str) or _SYMBOL.fullmatch(symbol) is None:
            raise MarketDataStoreError("Símbolo Binance Spot inválido.")
        # Persist only a stable error category, never exception text or secrets.
        safe_code = re.sub(r"[^A-Z0-9_]", "_", str(error_code).upper())[:48] or "MARKET_DATA_ERROR"
        now = _utc_now()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT INTO market_feed_health
                    (provider, symbol, status, last_success_at, last_error_at,
                     last_error_code, consecutive_errors, updated_at)
                   VALUES (?, ?, 'ERROR', NULL, ?, ?, 1, ?)
                   ON CONFLICT(provider, symbol) DO UPDATE SET
                    status='ERROR', last_error_at=excluded.last_error_at,
                    last_error_code=excluded.last_error_code,
                    consecutive_errors=market_feed_health.consecutive_errors + 1,
                    updated_at=excluded.updated_at""",
                (_PROVIDER, symbol, now, safe_code, now),
            )
            connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def snapshot(self, symbol: str) -> dict[str, Any]:
        if not isinstance(symbol, str) or _SYMBOL.fullmatch(symbol) is None:
            raise MarketDataStoreError("Símbolo Binance Spot inválido.")
        connection = self._connect()
        try:
            quote = connection.execute(
                "SELECT * FROM market_quote_latest WHERE provider=? AND symbol=?",
                (_PROVIDER, symbol),
            ).fetchone()
            health = connection.execute(
                "SELECT * FROM market_feed_health WHERE provider=? AND symbol=?",
                (_PROVIDER, symbol),
            ).fetchone()
            quote_data = dict(quote) if quote is not None else None
            health_data = dict(health) if health is not None else {
                "provider": _PROVIDER,
                "symbol": symbol,
                "status": "NOT_CONNECTED",
                "last_success_at": None,
                "last_error_at": None,
                "last_error_code": None,
                "consecutive_errors": 0,
                "updated_at": None,
            }
            if quote_data is not None:
                source_at = datetime.fromisoformat(
                    quote_data["source_event_at"].replace("Z", "+00:00")
                )
                age_ms = max(0, int((datetime.now(timezone.utc) - source_at).total_seconds() * 1000))
                quote_data["age_ms"] = age_ms
                quote_data["status"] = "STALE" if age_ms > 15000 else "FRESH"
                if quote_data["status"] == "STALE" and health_data["status"] == "FRESH":
                    now = _utc_now()
                    connection.execute(
                        "UPDATE market_feed_health SET status='STALE', updated_at=? "
                        "WHERE provider=? AND symbol=? AND status='FRESH'",
                        (now, _PROVIDER, symbol),
                    )
                    connection.commit()
                    health_data["status"] = "STALE"
                    health_data["updated_at"] = now
            return {
                "latest_quote": quote_data,
                "feed_health": health_data,
            }
        finally:
            connection.close()
