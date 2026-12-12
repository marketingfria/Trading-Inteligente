"""Descriptive volume and prior-range measurements for validated OHLCV bars.

This module emits observations only. It does not classify market regimes,
produce trading signals, recommend actions, or authorize execution.
"""
from __future__ import annotations

from decimal import Decimal, localcontext
from typing import Sequence

from .ohlcv import OHLCVBar


class MarketContextError(ValueError):
    """The OHLCV input cannot support a descriptive market-context calculation."""


def _decimal_text(value: Decimal) -> str:
    if not value.is_finite():
        raise MarketContextError("El contexto contiene un decimal no finito.")
    if value == 0:
        return "0"
    return format(value.normalize(), "f")


def calculate_volume_and_range_context(
    bars: Sequence[OHLCVBar],
) -> dict[str, str | None]:
    """Measure last-candle volume vs prior 20 and close vs prior 20-bar range.

    The evaluated candle is deliberately excluded from both reference windows.
    Callers must provide an already validated, closed, contiguous OHLCV series.
    """
    if not isinstance(bars, (tuple, list)):
        raise MarketContextError("Se requiere una secuencia OHLCV.")
    if not bars:
        raise MarketContextError("No hay velas OHLCV.")
    latest = bars[-1]
    if len(bars) < 21:
        return {
            "volume_base_last": None,
            "volume_base_sma20_previous": None,
            "relative_volume20": None,
            "volume_status": "INSUFFICIENT_HISTORY",
            "range_high20": None,
            "range_low20": None,
            "range_position": "INSUFFICIENT_HISTORY",
        }

    previous = bars[-21:-1]
    if any(
        not isinstance(bar, OHLCVBar)
        or bar.symbol != latest.symbol
        or bar.interval != latest.interval
        or not bar.is_closed
        for bar in (*previous, latest)
    ):
        raise MarketContextError("Las velas deben estar cerradas y compartir símbolo e intervalo.")
    if any(
        previous[index].open_time >= previous[index + 1].open_time
        for index in range(len(previous) - 1)
    ) or previous[-1].open_time >= latest.open_time:
        raise MarketContextError("Las velas deben estar ordenadas y sin duplicados.")

    volumes = [bar.volume for bar in previous]
    if any(not value.is_finite() or value < 0 for value in volumes) or not latest.volume.is_finite() or latest.volume < 0:
        raise MarketContextError("El volumen base debe ser finito y no negativo.")
    if any(
        not value.is_finite()
        for bar in (*previous, latest)
        for value in (bar.high, bar.low, bar.close)
    ):
        raise MarketContextError("Los precios deben ser finitos.")

    with localcontext() as context:
        context.prec = 50
        baseline = sum(volumes, Decimal("0")) / Decimal("20")
        current_volume = latest.volume
        relative = None if baseline == 0 else current_volume / baseline
        high = max(bar.high for bar in previous)
        low = min(bar.low for bar in previous)
        if latest.close > high:
            position = "CLOSE_ABOVE_PRIOR_RANGE"
        elif latest.close < low:
            position = "CLOSE_BELOW_PRIOR_RANGE"
        else:
            position = "INSIDE_PRIOR_RANGE"

    return {
        "volume_base_last": _decimal_text(current_volume),
        "volume_base_sma20_previous": _decimal_text(baseline),
        "relative_volume20": _decimal_text(relative) if relative is not None else None,
        "volume_status": "NO_BASELINE_VOLUME" if baseline == 0 else "READY",
        "range_high20": _decimal_text(high),
        "range_low20": _decimal_text(low),
        "range_position": position,
    }
