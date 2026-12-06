"""Safe request-window helpers for Binance Spot historical klines.

The caller owns the HTTP transport and must enforce timeouts/retries. These
helpers keep pagination deterministic and prevent overlapping or unbounded
requests. Binance endTime is inclusive; this API accepts an exclusive end.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

_INTERVALS = {
    "1m": timedelta(minutes=1),
    "3m": timedelta(minutes=3),
    "5m": timedelta(minutes=5),
    "15m": timedelta(minutes=15),
    "30m": timedelta(minutes=30),
    "1h": timedelta(hours=1),
    "2h": timedelta(hours=2),
    "4h": timedelta(hours=4),
    "6h": timedelta(hours=6),
    "8h": timedelta(hours=8),
    "12h": timedelta(hours=12),
    "1d": timedelta(days=1),
}
MAX_KLINES_LIMIT = 1000


class BinanceKlinePaginationError(ValueError):
    """Invalid or unsafe historical-kline pagination parameters."""


def _utc_milliseconds(value: datetime, field: str) -> int:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise BinanceKlinePaginationError(f"{field} debe incluir zona horaria UTC.")
    if value.utcoffset() != timedelta(0):
        raise BinanceKlinePaginationError(f"{field} debe estar expresado en UTC.")
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    delta = value - epoch
    if delta.microseconds % 1000:
        raise BinanceKlinePaginationError(f"{field} debe tener precisión de milisegundos.")
    return delta.days * 86_400_000 + delta.seconds * 1000 + delta.microseconds // 1000


def _interval_milliseconds(interval: str) -> int:
    duration = _INTERVALS.get(interval)
    if duration is None:
        raise BinanceKlinePaginationError("Intervalo Binance Spot no soportado.")
    return duration.days * 86_400_000 + duration.seconds * 1000


def build_binance_klines_params(
    *,
    symbol: str,
    interval: str,
    cursor: datetime,
    requested_end: datetime,
    limit: int = MAX_KLINES_LIMIT,
) -> dict[str, str | int]:
    """Build one bounded Binance REST page; requested_end is exclusive."""
    if (
        not isinstance(symbol, str)
        or not symbol.isascii()
        or not symbol.isalnum()
        or symbol != symbol.upper()
        or not 5 <= len(symbol) <= 20
    ):
        raise BinanceKlinePaginationError("symbol debe ser un identificador Binance válido en mayúsculas.")
    interval_ms = _interval_milliseconds(interval)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_KLINES_LIMIT:
        raise BinanceKlinePaginationError("limit debe estar entre 1 y 1000.")
    start_ms = _utc_milliseconds(cursor, "cursor")
    end_ms = _utc_milliseconds(requested_end, "requested_end")
    if start_ms % interval_ms:
        raise BinanceKlinePaginationError("cursor no está alineado con el intervalo solicitado.")
    if end_ms <= start_ms:
        raise BinanceKlinePaginationError("requested_end debe ser posterior al cursor.")
    if end_ms % interval_ms:
        raise BinanceKlinePaginationError("requested_end no está alineado con el intervalo solicitado.")
    return {
        "symbol": symbol,
        "interval": interval,
        "startTime": start_ms,
        "endTime": end_ms - 1,
        "limit": limit,
    }


def next_binance_klines_cursor(
    *,
    last_open_time: datetime,
    interval: str,
    requested_end: datetime,
) -> datetime | None:
    """Return the next non-overlapping page cursor, or None at range end."""
    duration_ms = _interval_milliseconds(interval)
    last_ms = _utc_milliseconds(last_open_time, "last_open_time")
    end_ms = _utc_milliseconds(requested_end, "requested_end")
    if last_ms % duration_ms:
        raise BinanceKlinePaginationError(
            "last_open_time no está alineado con el intervalo solicitado."
        )
    if last_ms >= end_ms:
        raise BinanceKlinePaginationError(
            "last_open_time debe ser anterior al final exclusivo solicitado."
        )
    next_cursor = last_open_time + _INTERVALS[interval]
    if _utc_milliseconds(next_cursor, "next_cursor") >= end_ms:
        return None
    return next_cursor
