"""Coherent read-only SQLite snapshot for the Android PAPER dashboard.

All persisted domains are read through one connection and one deferred
transaction. This module never updates feed health or any economic state.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
import sqlite3
from types import MappingProxyType
from typing import Any, Mapping

from trading_engine.android_database import connect_local_database_readonly
from trading_engine.local_store import canonical_decimal
from trading_engine.technical_analysis_store import SQLiteTechnicalAnalysisStore


class LocalSnapshotError(RuntimeError):
    """The coherent local PAPER snapshot could not be read safely."""


@dataclass(frozen=True, slots=True)
class LocalReadSnapshot:
    captured_at: str
    portfolio: Mapping[str, Any] | None
    market_data: Mapping[str, Any]
    symbol_data: Mapping[str, Mapping[str, Any]]
    market_rules: tuple[Mapping[str, Any], ...]
    cost_policies: tuple[Mapping[str, Any], ...]
    risk_policies: tuple[Mapping[str, Any], ...]
    orders: tuple[Mapping[str, Any], ...]
    technical_analysis: tuple[Mapping[str, Any], ...]
    technical_analysis_batch: Mapping[str, Any]
    session_vwap: Mapping[str, Any]
    unavailable_domains: tuple[str, ...] = ("cash_reservations", "fills", "asset_inventory")


def _freeze(value: Any) -> Any:
    """Recursively freeze snapshot containers so callers cannot mutate a read."""
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


def _dict_rows(rows) -> tuple[Mapping[str, Any], ...]:
    return tuple(_freeze(dict(row)) for row in rows)


def _ledger_snapshot(connection: sqlite3.Connection) -> Mapping[str, Any] | None:
    portfolios = connection.execute(
        "SELECT portfolio_id, currency, created_at FROM paper_portfolios ORDER BY created_at, portfolio_id"
    ).fetchall()
    if not portfolios:
        return None
    if len(portfolios) != 1:
        raise LocalSnapshotError("La base contiene más de una cartera PAPER.")
    portfolio = portfolios[0]
    entries = connection.execute(
        """SELECT entry_id, entry_type, amount, currency, description,
                  idempotency_key, created_at
           FROM paper_ledger_entries WHERE portfolio_id=?
           ORDER BY rowid""",
        (portfolio["portfolio_id"],),
    ).fetchall()
    initial = [row for row in entries if row["entry_type"] == "INITIAL_DEPOSIT"]
    if not entries or entries[0]["entry_type"] != "INITIAL_DEPOSIT":
        raise LocalSnapshotError("El depósito inicial debe ser el primer movimiento del ledger.")
    if len(initial) != 1:
        raise LocalSnapshotError("El ledger debe contener exactamente un depósito inicial.")
    balance = Decimal("0")
    for row in entries:
        if row["currency"] != portfolio["currency"] or row["currency"] != "USDT":
            raise LocalSnapshotError("La moneda del ledger no coincide con la cartera.")
        raw = row["amount"]
        try:
            normalized = canonical_decimal(raw)
            amount = Decimal(normalized)
        except (TypeError, ValueError, InvalidOperation) as exc:
            raise LocalSnapshotError("El ledger contiene un importe decimal inválido.") from exc
        if not isinstance(raw, str) or normalized != raw or amount == 0:
            raise LocalSnapshotError("El ledger contiene un importe no canónico o nulo.")
        if row["entry_type"] == "WITHDRAWAL" and amount >= 0:
            raise LocalSnapshotError("Un retiro del ledger debe ser negativo.")
        if row["entry_type"] in ("INITIAL_DEPOSIT", "DEPOSIT") and amount <= 0:
            raise LocalSnapshotError("Un depósito del ledger debe ser positivo.")
        if row["entry_type"] not in ("INITIAL_DEPOSIT", "DEPOSIT", "WITHDRAWAL"):
            raise LocalSnapshotError("El ledger contiene un tipo de movimiento desconocido.")
        balance += amount
    if initial[0]["amount"] is None or Decimal(initial[0]["amount"]) <= 0 or balance < 0:
        raise LocalSnapshotError("El saldo reconstruido del ledger no es válido.")
    return _freeze({
        "portfolio_id": portfolio["portfolio_id"],
        "currency": portfolio["currency"],
        "ledger_balance": str(balance),
        "ledger_entries": len(entries),
        "initial_deposit_count": len(initial),
    })


def _read_market_data(connection: sqlite3.Connection, symbol: str, now: datetime) -> dict[str, Any]:
    quote = connection.execute(
        "SELECT * FROM market_quote_latest WHERE provider='BINANCE_SPOT' AND symbol=?",
        (symbol,),
    ).fetchone()
    health = connection.execute(
        "SELECT * FROM market_feed_health WHERE provider='BINANCE_SPOT' AND symbol=?",
        (symbol,),
    ).fetchone()
    quote_data = dict(quote) if quote is not None else None
    health_data = dict(health) if health is not None else {
        "provider": "BINANCE_SPOT", "symbol": symbol, "status": "NOT_CONNECTED",
        "last_success_at": None, "last_error_at": None, "last_error_code": None,
        "consecutive_errors": 0, "updated_at": None,
    }
    if quote_data is not None:
        try:
            source = datetime.fromisoformat(quote_data["source_event_at"].replace("Z", "+00:00"))
            received = datetime.fromisoformat(quote_data["received_at"].replace("Z", "+00:00"))
            if source.tzinfo is None or source.utcoffset() is None:
                raise ValueError
            if received.tzinfo is None or received.utcoffset() is None:
                raise ValueError
            bid, ask, last = (
                Decimal(canonical_decimal(quote_data[key]))
                for key in ("bid", "ask", "last")
            )
            if any(not value.is_finite() or value <= 0 for value in (bid, ask, last)) or bid > ask:
                raise ValueError
            receive_delta_ms = int(
                (received.astimezone(timezone.utc) - source.astimezone(timezone.utc)).total_seconds() * 1000
            )
            persisted_age_ms = quote_data["age_ms"]
            if isinstance(persisted_age_ms, bool) or not isinstance(persisted_age_ms, int):
                raise ValueError
            if receive_delta_ms < -3000 or receive_delta_ms > 15000:
                raise ValueError
            if max(0, receive_delta_ms) != persisted_age_ms:
                raise ValueError
            if (received.astimezone(timezone.utc) - now).total_seconds() > 3:
                raise ValueError
        except (ValueError, TypeError, InvalidOperation, KeyError) as exc:
            raise LocalSnapshotError("La cotización persistida es inválida.") from exc
        age_ms = int((now - source.astimezone(timezone.utc)).total_seconds() * 1000)
        if age_ms < -3000:
            raise LocalSnapshotError("La cotización tiene una fecha futura fuera de tolerancia.")
        quote_data["age_ms"] = max(0, age_ms)
        quote_data["status"] = "FRESH" if age_ms <= 15000 else "STALE"
        if quote_data["status"] == "STALE" and health_data["status"] == "FRESH":
            # A read snapshot must not persist the derived STALE state.
            health_data["status"] = "STALE"
    return _freeze({"latest_quote": quote_data, "feed_health": health_data})



def _read_session_vwap(
    connection: sqlite3.Connection, symbol: str, now: datetime
) -> dict[str, Any]:
    """Read the current UTC session VWAP and derive freshness without writes."""
    session_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    session_start_text = session_start.isoformat(timespec="microseconds").replace("+00:00", "Z")
    expected_last_close = now.replace(second=0, microsecond=0) - timedelta(milliseconds=1)
    if expected_last_close < session_start:
        return _freeze({
            "provider": "BINANCE_SPOT", "symbol": symbol,
            "session_start": session_start_text, "status": "NOT_AVAILABLE",
            "freshness_status": "NO_CLOSED_CANDLES", "last_candle_close": None,
            "captured_at": None, "candle_count": 0, "expected_count": 0,
            "base_volume": None, "value": None, "error_code": None,
        })
    row = connection.execute(
        """SELECT provider, symbol, session_start, status, last_candle_close,
                  captured_at, candle_count, expected_count, base_volume, value, error_code
           FROM market_session_vwap_latest
           WHERE provider='BINANCE_SPOT' AND symbol=? AND session_start=?""",
        (symbol, session_start_text),
    ).fetchone()
    if row is None:
        return _freeze({
            "provider": "BINANCE_SPOT", "symbol": symbol,
            "session_start": session_start_text, "status": "NOT_AVAILABLE",
            "freshness_status": "MISSING", "last_candle_close": None,
            "captured_at": None, "candle_count": 0, "expected_count": 0,
            "base_volume": None, "value": None, "error_code": None,
        })

    data = dict(row)
    try:
        captured_at = datetime.fromisoformat(data["captured_at"].replace("Z", "+00:00"))
        if captured_at.tzinfo is None or captured_at.utcoffset() is None:
            raise ValueError
        captured_at = captured_at.astimezone(timezone.utc)
        if captured_at < session_start or (captured_at - now).total_seconds() > 3:
            raise ValueError
        captured_expected = int((captured_at - session_start).total_seconds() // 60)
        if not 1 <= captured_expected <= 1439 or data["expected_count"] != captured_expected:
            raise ValueError
        if (
            isinstance(data["candle_count"], bool)
            or not isinstance(data["candle_count"], int)
            or not 0 <= data["candle_count"] <= data["expected_count"]
        ):
            raise ValueError
        if not isinstance(data["base_volume"], str):
            raise ValueError
        volume = Decimal(data["base_volume"])
        if not volume.is_finite() or volume < 0:
            raise ValueError
        last_close = None
        if data["last_candle_close"] is not None:
            last_close = datetime.fromisoformat(
                data["last_candle_close"].replace("Z", "+00:00")
            )
            if last_close.tzinfo is None or last_close.utcoffset() is None:
                raise ValueError
            last_close = last_close.astimezone(timezone.utc)
            if last_close > captured_at:
                raise ValueError
        value = None
        if data["value"] is not None:
            if not isinstance(data["value"], str):
                raise ValueError
            value = Decimal(data["value"])
            if not value.is_finite() or value <= 0:
                raise ValueError
        if data["status"] == "READY":
            expected_record_close = session_start + timedelta(
                minutes=data["expected_count"], milliseconds=-1
            )
            if (
                data["candle_count"] != data["expected_count"]
                or last_close != expected_record_close
                or volume <= 0
                or value is None
                or data["error_code"] is not None
            ):
                raise ValueError
        elif data["status"] == "INCOMPLETE":
            if data["candle_count"] >= data["expected_count"] or value is not None:
                raise ValueError
        elif data["status"] == "NO_VOLUME":
            expected_record_close = session_start + timedelta(
                minutes=data["expected_count"], milliseconds=-1
            )
            if (
                data["candle_count"] != data["expected_count"]
                or last_close != expected_record_close
                or volume != 0
                or value is not None
            ):
                raise ValueError
        elif data["status"] == "ERROR":
            if value is not None or not data["error_code"]:
                raise ValueError
        else:
            raise ValueError
    except (ValueError, TypeError, InvalidOperation, KeyError, AttributeError) as exc:
        raise LocalSnapshotError("El registro VWAP de sesión persistido es inválido.") from exc

    if data["status"] == "READY":
        if last_close > expected_last_close:
            if (last_close - expected_last_close).total_seconds() > 3:
                raise LocalSnapshotError("El VWAP contiene una vela futura fuera de tolerancia.")
            freshness = "FRESH"
        elif last_close == expected_last_close:
            freshness = "FRESH"
        else:
            freshness = "STALE"
        if freshness == "STALE":
            value = None
    else:
        freshness = data["status"]

    data["freshness_status"] = freshness
    data["value"] = None if freshness == "STALE" else (
        None if value is None else format(value, "f")
    )
    return _freeze(data)

def read_local_snapshot(
    database_path: str | Path,
    *,
    symbol: str = "BTCUSDT",
    interval: str = "1m",
    now: datetime | None = None,
    timeout_seconds: float = 10.0,
) -> LocalReadSnapshot:
    """Read all currently implemented dashboard domains from one SQLite snapshot."""
    if not isinstance(symbol, str) or not symbol.endswith("USDT"):
        raise ValueError("Solo se admiten símbolos Spot USDT.")
    captured = now or datetime.now(timezone.utc)
    if captured.tzinfo is None or captured.utcoffset() is None:
        raise ValueError("La hora del snapshot debe incluir zona horaria.")
    captured = captured.astimezone(timezone.utc)
    captured_text = captured.isoformat(timespec="microseconds").replace("+00:00", "Z")
    database_file = Path(database_path).expanduser()
    if not database_file.is_file():
        # A first launch has no persisted state yet. Represent that absence
        # without creating a database, running migrations, or inventing values.
        return LocalReadSnapshot(
            captured_at=captured_text,
            portfolio=None,
            market_data=_freeze({
                "latest_quote": None,
                "feed_health": {
                    "provider": "BINANCE_SPOT",
                    "symbol": symbol,
                    "status": "NOT_CONNECTED",
                    "last_success_at": None,
                    "last_error_at": None,
                    "last_error_code": None,
                    "consecutive_errors": 0,
                    "updated_at": None,
                },
            }),
            symbol_data=_freeze({symbol: {
                "market_data": {
                    "latest_quote": None,
                    "feed_health": {
                        "provider": "BINANCE_SPOT", "symbol": symbol,
                        "status": "NOT_CONNECTED", "last_success_at": None,
                        "last_error_at": None, "last_error_code": None,
                        "consecutive_errors": 0, "updated_at": None,
                    },
                },
                "market_rules": (),
                "cost_policies": (),
                "session_vwap": {"status": "NOT_AVAILABLE", "freshness_status": "MISSING", "value": None},
            }}),
            market_rules=(),
            cost_policies=(),
            risk_policies=(),
            orders=(),
            technical_analysis=(),
            technical_analysis_batch=_freeze({
                "symbol": symbol, "status": "INCOMPLETE", "capture_id": None,
                "captured_at": None, "intervals": (None, None, None, None, None),
                "missing_intervals": ("1m", "5m", "15m", "1h", "4h"), "stale_intervals": (),
                "uncorrelated_intervals": (),
            }),
            session_vwap=_freeze({"status": "NOT_AVAILABLE", "freshness_status": "MISSING", "value": None}),
        )
    connection = connect_local_database_readonly(database_file, timeout_seconds=timeout_seconds)
    try:
        connection.execute("BEGIN")
        # This first SELECT establishes the WAL read snapshot for every later query.
        connection.execute("SELECT COUNT(*) FROM paper_portfolios").fetchone()
        portfolio = _ledger_snapshot(connection)
        risks = _dict_rows(connection.execute(
            "SELECT * FROM paper_local_risk_policies WHERE scope='GLOBAL_PAPER' ORDER BY version"
        ).fetchall())
        orders = _dict_rows(connection.execute(
            """SELECT o.*, l.status, l.version AS lifecycle_version, l.updated_at AS lifecycle_updated_at
               FROM paper_local_orders o
               LEFT JOIN paper_local_order_lifecycle l ON l.order_id=o.order_id
               ORDER BY o.created_at, o.order_id"""
        ).fetchall())
        for order in orders:
            if order["status"] is None or order["lifecycle_version"] is None:
                raise LocalSnapshotError("Una orden no tiene proyección de lifecycle.")

        # Every order is evaluated only against evidence for its own market.
        # The requested dashboard symbol is included even when it has no order.
        symbols = {symbol}
        for order in orders:
            order_symbol = order["symbol"]
            if (
                not isinstance(order_symbol, str)
                or len(order_symbol) < 5
                or len(order_symbol) > 20
                or not order_symbol.isascii()
                or not order_symbol.isalnum()
                or order_symbol != order_symbol.upper()
                or not order_symbol.endswith("USDT")
            ):
                raise LocalSnapshotError("Una orden contiene un símbolo Spot USDT inválido.")
            symbols.add(order_symbol)

        symbol_data = {}
        for market_symbol in sorted(symbols):
            market_data_for_symbol = _read_market_data(connection, market_symbol, captured)
            rules_for_symbol = _dict_rows(connection.execute(
                """SELECT * FROM paper_local_market_rules
                   WHERE symbol=? AND quote_currency='USDT' ORDER BY version""",
                (market_symbol,),
            ).fetchall())
            costs_for_symbol = _dict_rows(connection.execute(
                """SELECT * FROM paper_local_cost_policies
                   WHERE symbol=? AND quote_currency='USDT' ORDER BY version""",
                (market_symbol,),
            ).fetchall())
            session_vwap_for_symbol = _read_session_vwap(connection, market_symbol, captured)
            symbol_data[market_symbol] = _freeze({
                "market_data": market_data_for_symbol,
                "session_vwap": session_vwap_for_symbol,
                "market_rules": rules_for_symbol,
                "cost_policies": costs_for_symbol,
            })

        primary = symbol_data[symbol]
        market_data = primary["market_data"]
        primary_session_vwap = primary["session_vwap"]
        rules = primary["market_rules"]
        costs = primary["cost_policies"]
        approved_risks = [row for row in risks if row["status"] == "APPROVED"]
        if len(approved_risks) > 1:
            raise LocalSnapshotError("Hay varias políticas de riesgo globales aprobadas.")
        technical_store = SQLiteTechnicalAnalysisStore(database_path)
        technical = technical_store.snapshot(
            symbol, interval, connection=connection, now=captured
        )
        analysis = (_freeze(technical),) if technical is not None else ()
        technical_batch = technical_store.snapshot_batch(
            symbol, connection=connection, now=captured
        )
        connection.commit()
        return LocalReadSnapshot(
            captured_at=captured_text,
            portfolio=portfolio,
            market_data=market_data,
            symbol_data=_freeze(symbol_data),
            market_rules=rules,
            cost_policies=costs,
            risk_policies=risks,
            orders=orders,
            technical_analysis=analysis,
            technical_analysis_batch=_freeze(technical_batch),
            session_vwap=primary_session_vwap,
        )
    except sqlite3.OperationalError as exc:
        if connection.in_transaction:
            connection.rollback()
        if "locked" in str(exc).lower() or "busy" in str(exc).lower():
            raise LocalSnapshotError("SQLite está ocupado; el snapshot se descartó sin datos parciales.") from exc
        raise LocalSnapshotError("No se pudo leer el snapshot SQLite.") from exc
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()
