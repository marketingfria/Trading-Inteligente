"""Pure time-window contract for coordinated multi-interval OHLCV capture.

This module performs no network access, persistence, indicator calculation,
recommendation, or execution. All intervals share one exchange server timestamp.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


_INTERVAL_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000}


class CoordinatedCaptureError(ValueError):
    """The shared exchange timestamp or requested capture window is invalid."""


@dataclass(frozen=True, slots=True)
class OHLCVWindow:
    interval: str
    requested_start: datetime
    requested_end: datetime
    captured_at: datetime
    limit: int


def _epoch_milliseconds(value: datetime) -> int:
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    delta = value - epoch
    return delta.days * 86_400_000 + delta.seconds * 1000 + delta.microseconds // 1000


def build_coordinated_ohlcv_windows(
    server_time_ms: int,
    *,
    intervals: tuple[str, ...] = ("1m", "5m", "15m"),
    limit: int = 500,
) -> tuple[OHLCVWindow, ...]:
    """Build independently aligned windows sharing one Binance server time."""
    if isinstance(server_time_ms, bool) or not isinstance(server_time_ms, int) or server_time_ms <= 0:
        raise CoordinatedCaptureError("La hora del servidor debe ser un entero positivo en milisegundos.")
    if not isinstance(intervals, tuple) or not intervals or len(set(intervals)) != len(intervals):
        raise CoordinatedCaptureError("Los intervalos deben ser una tupla no vacía y sin duplicados.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 34 <= limit <= 500:
        raise CoordinatedCaptureError("La ventana debe contener entre 34 y 500 velas.")

    try:
        captured_at = datetime.fromtimestamp(server_time_ms / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError) as exc:
        raise CoordinatedCaptureError("La hora del servidor está fuera de rango.") from exc

    windows = []
    for interval in intervals:
        duration_ms = _INTERVAL_MS.get(interval)
        if duration_ms is None:
            raise CoordinatedCaptureError("Solo se admiten los intervalos 1m, 5m y 15m.")
        end_ms = (server_time_ms // duration_ms) * duration_ms
        start_ms = end_ms - (duration_ms * limit)
        if start_ms < 0:
            raise CoordinatedCaptureError("No existe historial suficiente para construir la ventana.")
        start = datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc)
        end = datetime.fromtimestamp(end_ms / 1000, tz=timezone.utc)
        if end <= start or end > captured_at:
            raise CoordinatedCaptureError("La ventana temporal calculada no es válida.")
        windows.append(OHLCVWindow(
            interval=interval,
            requested_start=start,
            requested_end=end,
            captured_at=captured_at,
            limit=limit,
        ))
    return tuple(windows)
