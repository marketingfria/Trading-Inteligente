"""SQLite persistence for the isolated current-UTC-session VWAP dataset.

This store is informational only. It never creates signals, orders, reservations,
fills, positions, or execution permissions.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
import sqlite3

from .android_database import connect_local_database

_SYMBOL = re.compile(r"^[A-Z0-9]{5,20}$")
_ERROR_CODE = re.compile(r"^[A-Z0-9_]{1,64}$")
_STATUSES = {"READY", "INCOMPLETE", "NO_VOLUME", "ERROR"}


class SessionVWAPStoreError(ValueError):
    """A session VWAP record is invalid or conflicts with persisted state."""


@dataclass(frozen=True, slots=True)
class SessionVWAPRecord:
    symbol: str
    session_start: datetime
    status: str
    captured_at: datetime
    candle_count: int
    expected_count: int
    base_volume: Decimal
    last_candle_close: datetime | None = None
    value: Decimal | None = None
    error_code: str | None = None


def _timestamp(value: datetime, field: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise SessionVWAPStoreError(f"{field} debe incluir zona horaria.")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _decimal(value: Decimal, field: str, *, positive: bool = False) -> str:
    if isinstance(value, bool):
        raise SessionVWAPStoreError(f"{field} no es válido.")
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise SessionVWAPStoreError(f"{field} no es válido.") from exc
    if not number.is_finite() or (positive and number <= 0) or (not positive and number < 0):
        raise SessionVWAPStoreError(f"{field} debe ser finito y no negativo.")
    return format(number, "f")


def _validate(record: SessionVWAPRecord) -> dict[str, object]:
    if not isinstance(record, SessionVWAPRecord):
        raise SessionVWAPStoreError("Se requiere SessionVWAPRecord.")
    if not isinstance(record.symbol, str) or _SYMBOL.fullmatch(record.symbol) is None:
        raise SessionVWAPStoreError("Símbolo no válido.")
    start = _timestamp(record.session_start, "session_start")
    parsed_start = datetime.fromisoformat(start.replace("Z", "+00:00"))
    if parsed_start.hour or parsed_start.minute or parsed_start.second or parsed_start.microsecond:
        raise SessionVWAPStoreError("La sesión debe comenzar a las 00:00 UTC.")
    captured = _timestamp(record.captured_at, "captured_at")
    if record.session_start.astimezone(timezone.utc) >= record.captured_at.astimezone(timezone.utc):
        raise SessionVWAPStoreError("La captura debe ser posterior al inicio de sesión.")
    if record.status not in _STATUSES:
        raise SessionVWAPStoreError("Estado VWAP no admitido.")
    for name, value in (("candle_count", record.candle_count), ("expected_count", record.expected_count)):
        if isinstance(value, bool) or not isinstance(value, int):
            raise SessionVWAPStoreError(f"{name} debe ser entero.")
    if not 1 <= record.expected_count <= 1439 or not 0 <= record.candle_count <= record.expected_count:
        raise SessionVWAPStoreError("Cantidad de velas fuera del límite de sesión.")
    volume = _decimal(record.base_volume, "base_volume")
    value = None if record.value is None else _decimal(record.value, "value", positive=True)
    last_close = None if record.last_candle_close is None else _timestamp(record.last_candle_close, "last_candle_close")
    last_close_dt = (
        None if last_close is None
        else datetime.fromisoformat(last_close.replace("Z", "+00:00"))
    )
    captured_dt = datetime.fromisoformat(captured.replace("Z", "+00:00"))
    error_code = record.error_code
    if error_code is not None and (not isinstance(error_code, str) or _ERROR_CODE.fullmatch(error_code) is None):
        raise SessionVWAPStoreError("Código de error no válido.")

    if record.status == "READY":
        expected_last_close = parsed_start + timedelta(
            minutes=record.expected_count, milliseconds=-1
        )
        if (
            record.candle_count != record.expected_count
            or last_close_dt != expected_last_close
            or last_close_dt >= captured_dt
            or value is None
            or Decimal(volume) <= 0
            or error_code is not None
        ):
            raise SessionVWAPStoreError("READY requiere sesión completa, volumen y VWAP positivos.")
    elif record.status == "INCOMPLETE":
        if record.candle_count >= record.expected_count or value is not None or error_code is not None:
            raise SessionVWAPStoreError("INCOMPLETE requiere velas faltantes y ningún VWAP.")
    elif record.status == "NO_VOLUME":
        expected_last_close = parsed_start + timedelta(
            minutes=record.expected_count, milliseconds=-1
        )
        if (
            record.candle_count != record.expected_count
            or last_close_dt != expected_last_close
            or last_close_dt >= captured_dt
            or Decimal(volume) != 0
            or value is not None
            or error_code is not None
        ):
            raise SessionVWAPStoreError("NO_VOLUME requiere sesión completa y volumen base cero.")
    elif record.status == "ERROR":
        if value is not None or error_code is None:
            raise SessionVWAPStoreError("ERROR requiere código y no puede contener VWAP.")

    return {
        "provider": "BINANCE_SPOT",
        "symbol": record.symbol,
        "session_start": start,
        "status": record.status,
        "last_candle_close": last_close,
        "captured_at": captured,
        "candle_count": record.candle_count,
        "expected_count": record.expected_count,
        "base_volume": volume,
        "value": value,
        "error_code": error_code,
    }


class SQLiteSessionVWAPStore:
    """Stores one monotonic status record per provider, symbol and UTC session."""

    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)

    def save(self, record: SessionVWAPRecord) -> dict[str, object]:
        item = _validate(record)
        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                """SELECT provider, symbol, session_start, status, last_candle_close,
                          captured_at, candle_count, expected_count, base_volume, value, error_code
                   FROM market_session_vwap_latest
                   WHERE provider=? AND symbol=? AND session_start=?""",
                (item["provider"], item["symbol"], item["session_start"]),
            ).fetchone()
            if existing is not None:
                current = dict(existing)
                if item["captured_at"] < current["captured_at"]:
                    raise SessionVWAPStoreError("Una captura anterior no puede reemplazar el estado más reciente.")
                if item["captured_at"] == current["captured_at"]:
                    if all(current[key] == value for key, value in item.items()):
                        connection.commit()
                        return current
                    raise SessionVWAPStoreError("Capturas iguales con contenido distinto requieren revisión.")
            connection.execute(
                """INSERT INTO market_session_vwap_latest (
                    provider, symbol, session_start, status, last_candle_close,
                    captured_at, candle_count, expected_count, base_volume, value, error_code
                ) VALUES (
                    :provider, :symbol, :session_start, :status, :last_candle_close,
                    :captured_at, :candle_count, :expected_count, :base_volume, :value, :error_code
                )
                ON CONFLICT(provider, symbol, session_start) DO UPDATE SET
                    status=excluded.status,
                    last_candle_close=excluded.last_candle_close,
                    captured_at=excluded.captured_at,
                    candle_count=excluded.candle_count,
                    expected_count=excluded.expected_count,
                    base_volume=excluded.base_volume,
                    value=excluded.value,
                    error_code=excluded.error_code""",
                item,
            )
            connection.commit()
            return dict(connection.execute(
                """SELECT provider, symbol, session_start, status, last_candle_close,
                          captured_at, candle_count, expected_count, base_volume, value, error_code
                   FROM market_session_vwap_latest
                   WHERE provider=? AND symbol=? AND session_start=?""",
                (item["provider"], item["symbol"], item["session_start"]),
            ).fetchone())
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def save_result(self, result, *, captured_at: datetime, expected_count: int) -> dict[str, object]:
        """Persist a validated calculation result without changing its semantics."""
        from .session_vwap import SessionVWAPResult
        if not isinstance(result, SessionVWAPResult):
            raise SessionVWAPStoreError("Se requiere SessionVWAPResult.")
        return self.save(SessionVWAPRecord(
            symbol=result.symbol,
            session_start=result.session_start,
            status="READY",
            captured_at=captured_at,
            candle_count=result.candle_count,
            expected_count=expected_count,
            base_volume=result.base_volume,
            last_candle_close=result.last_candle_close,
            value=result.value,
        ))

    def snapshot(
        self, symbol: str, session_start: datetime, *,
        connection: sqlite3.Connection | None = None,
    ) -> dict[str, object] | None:
        if not isinstance(symbol, str) or _SYMBOL.fullmatch(symbol) is None:
            raise SessionVWAPStoreError("Símbolo no válido.")
        start = _timestamp(session_start, "session_start")
        owns_connection = connection is None
        db = connection or connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            row = db.execute(
                """SELECT provider, symbol, session_start, status, last_candle_close,
                          captured_at, candle_count, expected_count, base_volume, value, error_code
                   FROM market_session_vwap_latest
                   WHERE provider='BINANCE_SPOT' AND symbol=? AND session_start=?""",
                (symbol, start),
            ).fetchone()
            return None if row is None else dict(row)
        finally:
            if owns_connection:
                db.close()
