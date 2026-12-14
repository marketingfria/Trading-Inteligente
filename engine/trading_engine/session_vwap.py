"""Pure Decimal VWAP calculation for a complete current UTC session.

This module consumes an already validated one-minute OHLCV session. It does
not fetch data, persist state, create signals, or authorize trading.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, localcontext

from .ohlcv import ValidatedDataset


class SessionVWAPError(ValueError):
    """The supplied dataset is not a complete, usable UTC VWAP session."""


@dataclass(frozen=True, slots=True)
class SessionVWAPResult:
    symbol: str
    session_start: datetime
    last_candle_close: datetime
    candle_count: int
    base_volume: Decimal
    value: Decimal


def calculate_session_vwap(dataset: ValidatedDataset) -> SessionVWAPResult:
    """Calculate session VWAP from typical price weighted by base-asset volume."""
    if not isinstance(dataset, ValidatedDataset):
        raise SessionVWAPError("Se requiere un ValidatedDataset.")
    manifest = dataset.manifest
    bars = dataset.bars
    if not bars or manifest.bar_count != len(bars):
        raise SessionVWAPError("El dataset no contiene una sesión verificable.")
    if manifest.interval != "1m" or manifest.gaps:
        raise SessionVWAPError("VWAP requiere velas 1m continuas y sin huecos.")
    if manifest.requested_start.tzinfo is None or manifest.requested_end.tzinfo is None:
        raise SessionVWAPError("Los límites de sesión deben tener zona horaria.")
    start = manifest.requested_start
    end = manifest.requested_end
    if start.utcoffset() != timedelta(0) or end.utcoffset() != timedelta(0):
        raise SessionVWAPError("Los límites de sesión deben estar en UTC.")
    expected_start = start.replace(hour=0, minute=0, second=0, microsecond=0)
    if start != expected_start:
        raise SessionVWAPError("La sesión debe comenzar a las 00:00 UTC.")
    if end <= start or end.second or end.microsecond:
        raise SessionVWAPError("El fin de sesión debe coincidir con un límite de minuto.")
    expected_count = int((end - start).total_seconds() // 60)
    if expected_count < 1 or expected_count > 1439 or len(bars) != expected_count:
        raise SessionVWAPError("La sesión no contiene todas las velas cerradas esperadas.")
    if manifest.captured_at.tzinfo is None or manifest.captured_at.utcoffset() != timedelta(0):
        raise SessionVWAPError("La captura debe estar expresada en UTC.")

    expected_open = start
    weighted_total = Decimal("0")
    total_volume = Decimal("0")
    with localcontext() as context:
        context.prec = 50
        for bar in bars:
            if (
                bar.symbol != manifest.symbol
                or bar.interval != "1m"
                or bar.open_time != expected_open
                or not bar.is_closed
                or bar.close_time >= manifest.captured_at
            ):
                raise SessionVWAPError("La sesión contiene una vela inválida o fuera de orden.")
            typical_price = (bar.high + bar.low + bar.close) / Decimal("3")
            weighted_total += typical_price * bar.volume
            total_volume += bar.volume
            expected_open += timedelta(minutes=1)

        if expected_open != end:
            raise SessionVWAPError("La sesión no alcanza la última vela cerrada.")
        if total_volume <= 0:
            raise SessionVWAPError("El volumen base total debe ser estrictamente positivo.")
        value = weighted_total / total_volume

    if not value.is_finite() or value <= 0:
        raise SessionVWAPError("El resultado VWAP no es válido.")
    return SessionVWAPResult(
        symbol=manifest.symbol,
        session_start=start,
        last_candle_close=bars[-1].close_time,
        candle_count=len(bars),
        base_volume=total_volume,
        value=value,
    )
