"""Deterministic Decimal technical indicators for validated OHLCV datasets.

Indicators are descriptive market measurements only. This module does not
produce buy/sell signals, approve risk, create orders, or authorize execution.
"""
from __future__ import annotations

from decimal import Decimal, localcontext
from typing import Iterable

from .ohlcv import OHLCVBar, ValidatedDataset, validate_ohlcv_dataset
from .market_context import calculate_volume_and_range_context


class TechnicalIndicatorError(ValueError):
    """OHLCV history is insufficient or inconsistent for indicator calculation."""


def _ema(values: list[Decimal], period: int) -> list[Decimal | None]:
    if len(values) < period:
        return [None] * len(values)
    result: list[Decimal | None] = [None] * (period - 1)
    previous = sum(values[:period], Decimal("0")) / Decimal(period)
    result.append(previous)
    alpha = Decimal("2") / Decimal(period + 1)
    for value in values[period:]:
        previous = (value * alpha) + (previous * (Decimal("1") - alpha))
        result.append(previous)
    return result


def _rsi_wilder(values: list[Decimal], period: int = 14) -> Decimal:
    changes = [values[index] - values[index - 1] for index in range(1, len(values))]
    gains = [max(change, Decimal("0")) for change in changes]
    losses = [max(-change, Decimal("0")) for change in changes]
    average_gain = sum(gains[:period], Decimal("0")) / Decimal(period)
    average_loss = sum(losses[:period], Decimal("0")) / Decimal(period)
    for index in range(period, len(gains)):
        average_gain = (average_gain * Decimal(period - 1) + gains[index]) / Decimal(period)
        average_loss = (average_loss * Decimal(period - 1) + losses[index]) / Decimal(period)
    if average_gain == 0 and average_loss == 0:
        return Decimal("50")
    if average_loss == 0:
        return Decimal("100")
    relative_strength = average_gain / average_loss
    return Decimal("100") - (Decimal("100") / (Decimal("1") + relative_strength))


def _decimal_text(value: Decimal) -> str:
    if value == 0:
        return "0"
    return format(value, "f")


def _atr_wilder(bars: tuple[OHLCVBar, ...], period: int = 14) -> Decimal:
    """Calculate ATR using true range and Wilder smoothing on closed candles."""
    if len(bars) <= period:
        raise TechnicalIndicatorError("Se requieren al menos 15 velas para ATR(14).")
    true_ranges: list[Decimal] = []
    for index in range(1, len(bars)):
        current = bars[index]
        previous_close = bars[index - 1].close
        true_ranges.append(max(
            current.high - current.low,
            abs(current.high - previous_close),
            abs(current.low - previous_close),
        ))
    average = sum(true_ranges[:period], Decimal("0")) / Decimal(period)
    for value in true_ranges[period:]:
        average = (average * Decimal(period - 1) + value) / Decimal(period)
    return average



def _adx_wilder(
    bars: tuple[OHLCVBar, ...], period: int = 14
) -> tuple[Decimal | None, Decimal | None, Decimal | None, Decimal | None]:
    """Return latest +DI, -DI, DX and ADX using Wilder's directional system.

    The first directional observation uses bars[0] as the reference candle.
    Initial smoothed sums use the first period directional observations;
    the first ADX is the SMA of period DX values. ADX(14) first exists
    with 28 closed candles.
    """
    if len(bars) <= period:
        return None, None, None, None

    true_ranges: list[Decimal] = []
    plus_movements: list[Decimal] = []
    minus_movements: list[Decimal] = []
    for index in range(1, len(bars)):
        current = bars[index]
        previous = bars[index - 1]
        up_move = current.high - previous.high
        down_move = previous.low - current.low
        plus_movements.append(
            up_move if up_move > down_move and up_move > 0 else Decimal("0")
        )
        minus_movements.append(
            down_move if down_move > up_move and down_move > 0 else Decimal("0")
        )
        true_ranges.append(max(
            current.high - current.low,
            abs(current.high - previous.close),
            abs(current.low - previous.close),
        ))

    smoothed_tr = sum(true_ranges[:period], Decimal("0"))
    smoothed_plus = sum(plus_movements[:period], Decimal("0"))
    smoothed_minus = sum(minus_movements[:period], Decimal("0"))

    def directional_values() -> tuple[Decimal, Decimal, Decimal]:
        if smoothed_tr == 0:
            current_plus = Decimal("0")
            current_minus = Decimal("0")
        else:
            current_plus = Decimal("100") * smoothed_plus / smoothed_tr
            current_minus = Decimal("100") * smoothed_minus / smoothed_tr
        directional_sum = current_plus + current_minus
        current_dx = (
            Decimal("0")
            if directional_sum == 0
            else Decimal("100") * abs(current_plus - current_minus) / directional_sum
        )
        return current_plus, current_minus, current_dx

    plus_di, minus_di, first_dx = directional_values()
    dx_values = [first_dx]
    dx = first_dx
    adx: Decimal | None = None

    for index in range(period, len(true_ranges)):
        smoothed_tr = smoothed_tr - (smoothed_tr / Decimal(period)) + true_ranges[index]
        smoothed_plus = smoothed_plus - (smoothed_plus / Decimal(period)) + plus_movements[index]
        smoothed_minus = smoothed_minus - (smoothed_minus / Decimal(period)) + minus_movements[index]
        plus_di, minus_di, dx = directional_values()
        dx_values.append(dx)

        if len(dx_values) == period:
            adx = sum(dx_values, Decimal("0")) / Decimal(period)
        elif len(dx_values) > period and adx is not None:
            adx = (adx * Decimal(period - 1) + dx) / Decimal(period)

    return plus_di, minus_di, dx, adx


def _bollinger_bands(
    closes: list[Decimal],
    period: int = 20,
    multiplier: Decimal = Decimal("2"),
) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    """Return SMA, upper and lower Bollinger bands using population deviation."""
    if len(closes) < period:
        return None, None, None
    if period < 2 or multiplier < 0:
        raise TechnicalIndicatorError("Parámetros Bollinger no válidos.")
    window = closes[-period:]
    with localcontext() as context:
        context.prec = 28
        mean = sum(window, Decimal("0")) / Decimal(period)
        variance = sum(
            ((value - mean) * (value - mean) for value in window),
            Decimal("0"),
        ) / Decimal(period)
        deviation = variance.sqrt()
        width = multiplier * deviation
        return mean, mean + width, mean - width


def _calculate_technical_indicators(dataset: ValidatedDataset) -> dict[str, object]:
    """Calculate RSI, EMA, MACD, ATR and Wilder ADX(14) from closed candles."""
    if not isinstance(dataset, ValidatedDataset) or not dataset.bars:
        raise TechnicalIndicatorError("Se requiere un dataset OHLCV validado.")
    if len(dataset.bars) < 34:
        raise TechnicalIndicatorError("Se requieren al menos 34 velas cerradas para el calentamiento de indicadores.")

    manifest = dataset.manifest
    try:
        validated = validate_ohlcv_dataset(
            dataset.bars,
            requested_start=manifest.requested_start,
            requested_end=manifest.requested_end,
            captured_at=manifest.captured_at,
            allow_gaps=False,
        )
    except Exception as exc:
        raise TechnicalIndicatorError("El historial OHLCV no es continuo o válido.") from exc

    bars = validated.bars
    closes = [bar.close for bar in bars]
    ema12 = _ema(closes, 12)
    ema26 = _ema(closes, 26)
    ema50 = _ema(closes, 50)
    ema200 = _ema(closes, 200)
    di_plus, di_minus, dx, adx = _adx_wilder(bars)
    bollinger_middle, bollinger_upper, bollinger_lower = _bollinger_bands(closes)
    macd_values = [
        ema12[index] - ema26[index]
        for index in range(len(closes))
        if ema12[index] is not None and ema26[index] is not None
    ]
    signal_values = _ema(macd_values, 9)
    macd_last = macd_values[-1]
    signal_last = signal_values[-1]
    if signal_last is None:
        raise TechnicalIndicatorError("El MACD todavía no completó su periodo de calentamiento.")

    volume_context = calculate_volume_and_range_context(bars)
    last_close = closes[-1]
    atr_value = _atr_wilder(bars)
    atr_percent = (atr_value / last_close) * Decimal("100")
    bollinger_bandwidth = None
    if bollinger_middle is not None and bollinger_middle > 0:
        bollinger_bandwidth = ((bollinger_upper - bollinger_lower) / bollinger_middle) * Decimal("100")
    if ema50[-1] is None or ema200[-1] is None:
        directional_structure = "UNAVAILABLE"
    elif last_close > ema50[-1] and ema50[-1] > ema200[-1]:
        directional_structure = "UP"
    elif last_close < ema50[-1] and ema50[-1] < ema200[-1]:
        directional_structure = "DOWN"
    else:
        directional_structure = "MIXED"
    if di_plus is None or di_minus is None:
        directional_pressure = "UNAVAILABLE"
    elif di_plus > di_minus:
        directional_pressure = "UP"
    elif di_minus > di_plus:
        directional_pressure = "DOWN"
    else:
        directional_pressure = "NEUTRAL"

    return {
        "status": "READY",
        "symbol": manifest.symbol,
        "interval": manifest.interval,
        "bar_count": len(bars),
        "last_closed_at": bars[-1].close_time.isoformat(),
        "last_close": _decimal_text(closes[-1]),
        "indicators": {
            "rsi_14": _decimal_text(_rsi_wilder(closes)),
            "ema_12": _decimal_text(ema12[-1]),  # type: ignore[arg-type]
            "ema_26": _decimal_text(ema26[-1]),  # type: ignore[arg-type]
            "ema_50": _decimal_text(ema50[-1]) if ema50[-1] is not None else None,
            "ema_200": _decimal_text(ema200[-1]) if ema200[-1] is not None else None,
            "atr_14": _decimal_text(atr_value),
            "atr_percent": _decimal_text(atr_percent),
            "bollinger_bandwidth_percent": _decimal_text(bollinger_bandwidth) if bollinger_bandwidth is not None else None,
            "directional_structure": directional_structure,
            "directional_pressure": directional_pressure,
            "di_plus_14": _decimal_text(di_plus) if di_plus is not None else None,
            "di_minus_14": _decimal_text(di_minus) if di_minus is not None else None,
            "dx_14": _decimal_text(dx) if dx is not None else None,
            "adx_14": _decimal_text(adx) if adx is not None else None,
            "bollinger_middle_20": _decimal_text(bollinger_middle) if bollinger_middle is not None else None,
            "bollinger_upper_20_2": _decimal_text(bollinger_upper) if bollinger_upper is not None else None,
            "bollinger_lower_20_2": _decimal_text(bollinger_lower) if bollinger_lower is not None else None,
            **volume_context,
            "macd_12_26": _decimal_text(macd_last),
            "macd_signal_9": _decimal_text(signal_last),
            "macd_histogram": _decimal_text(macd_last - signal_last),
        },
        "recommendation": None,
        "strategy_evaluation_enabled": False,
        "execution_authorized": False,
        "message": "Indicadores calculados sobre velas cerradas; no constituyen una señal de compra o venta.",
    }



def calculate_technical_indicators(dataset: ValidatedDataset) -> dict[str, object]:
    """Calculate indicators under a fixed Decimal precision, independent of callers."""
    with localcontext() as context:
        context.prec = 28
        return _calculate_technical_indicators(dataset)
