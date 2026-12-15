"""Deterministic, descriptive coordination of five technical timeframes.

This module is PAPER research only. It never emits BUY/SELL, evaluates a
strategy, approves risk, creates orders, or authorizes execution.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any


_INTERVALS = ("1m", "5m", "15m", "1h", "4h")
_DIRECTIONS = {"UP", "DOWN"}
_ALLOWED_STRUCTURE = _DIRECTIONS | {"MIXED", "UNAVAILABLE"}
_ALLOWED_PRESSURE = _DIRECTIONS | {"NEUTRAL", "UNAVAILABLE"}


class MultiTimeframeCoordinationError(ValueError):
    """The coordinated snapshot cannot be safely interpreted."""


def _number(value: Any, label: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise MultiTimeframeCoordinationError(f"{label} ausente o no válido.")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise MultiTimeframeCoordinationError(f"{label} no es numérico.") from exc
    if not number.is_finite():
        raise MultiTimeframeCoordinationError(f"{label} no es finito.")
    return number


def coordinate_timeframes(batch: dict[str, Any]) -> dict[str, Any]:
    """Describe timeframe agreement from one fresh, correlated five-frame batch.

    The output is deliberately non-operational: decision is always WAIT and
    strategy_evaluation_enabled/execution_authorized are always False.
    """
    if not isinstance(batch, dict):
        raise MultiTimeframeCoordinationError("Se requiere una captura coordinada.")
    if batch.get("status") != "READY":
        raise MultiTimeframeCoordinationError("La captura no está READY.")
    symbol = batch.get("symbol")
    capture_id = batch.get("capture_id")
    captured_at = batch.get("captured_at")
    if not isinstance(symbol, str) or not symbol:
        raise MultiTimeframeCoordinationError("Símbolo no válido.")
    if not isinstance(capture_id, str) or not capture_id.strip():
        raise MultiTimeframeCoordinationError("Falta la identidad de captura.")
    if not isinstance(captured_at, str) or not captured_at.strip():
        raise MultiTimeframeCoordinationError("Falta la hora de captura.")

    rows = batch.get("intervals")
    if not isinstance(rows, (tuple, list)) or len(rows) != len(_INTERVALS):
        raise MultiTimeframeCoordinationError("Se requieren exactamente cinco temporalidades.")
    by_interval: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise MultiTimeframeCoordinationError("Fila de temporalidad no válida.")
        interval = row.get("interval")
        if interval not in _INTERVALS or interval in by_interval:
            raise MultiTimeframeCoordinationError("Temporalidades ausentes o duplicadas.")
        if row.get("symbol") != symbol:
            raise MultiTimeframeCoordinationError("Los símbolos no coinciden.")
        if row.get("capture_id") != capture_id or row.get("captured_at") != captured_at:
            raise MultiTimeframeCoordinationError("Las temporalidades no pertenecen a la misma captura.")
        if row.get("status") != "READY" or row.get("freshness_status") != "FRESH":
            raise MultiTimeframeCoordinationError(f"{interval} no está READY y FRESH.")
        age_ms = row.get("age_ms")
        if isinstance(age_ms, bool) or not isinstance(age_ms, int) or age_ms < 0:
            raise MultiTimeframeCoordinationError(f"Antigüedad de {interval} no válida.")
        last_close = _number(row.get("last_close"), f"Último cierre de {interval}")
        if last_close <= 0:
            raise MultiTimeframeCoordinationError(f"Último cierre de {interval} debe ser positivo.")
        indicators = row.get("indicators")
        if not isinstance(indicators, dict):
            raise MultiTimeframeCoordinationError(f"Faltan indicadores de {interval}.")
        structure = indicators.get("directional_structure")
        pressure = indicators.get("directional_pressure")
        if structure not in _ALLOWED_STRUCTURE or pressure not in _ALLOWED_PRESSURE:
            raise MultiTimeframeCoordinationError(f"Clasificación direccional de {interval} no válida.")
        by_interval[interval] = row
    if set(by_interval) != set(_INTERVALS):
        raise MultiTimeframeCoordinationError("Falta una temporalidad requerida.")

    def labels(interval: str) -> tuple[str, str]:
        indicators = by_interval[interval]["indicators"]
        return indicators["directional_structure"], indicators["directional_pressure"]

    structure_4h, pressure_4h = labels("4h")
    structure_1h, pressure_1h = labels("1h")
    context = "MIXED"
    reasons: list[str] = []
    if structure_4h in _DIRECTIONS and structure_1h in _DIRECTIONS and structure_4h != structure_1h:
        context = "CONFLICT"
        reasons.append("4h y 1h presentan estructuras opuestas.")
    elif structure_4h in _DIRECTIONS and structure_1h == structure_4h:
        if pressure_4h == structure_4h and pressure_1h == structure_1h:
            context = "BULLISH" if structure_4h == "UP" else "BEARISH"
        else:
            context = "MIXED"
            reasons.append("La presión direccional no confirma conjuntamente la estructura de 4h y 1h.")
    else:
        context = "MIXED"
        reasons.append("4h o 1h no ofrecen una estructura direccional coincidente.")

    direction = "UP" if context == "BULLISH" else "DOWN" if context == "BEARISH" else None
    opportunity = "NOT_ASSESSED"
    confirmation = "NOT_ASSESSED"
    timing = "NOT_ASSESSED"
    if direction is not None:
        s15, p15 = labels("15m")
        if s15 == direction and p15 == direction:
            opportunity = "ALIGNED"
        else:
            opportunity = "NOT_CONFIRMED"
            reasons.append("15m no confirma estructura y presión en la dirección del contexto.")

        s5, p5 = labels("5m")
        if s5 == direction and p5 == direction:
            confirmation = "ALIGNED"
        else:
            confirmation = "NOT_CONFIRMED"
            reasons.append("5m no confirma estructura y presión en la dirección del contexto.")

        s1, p1 = labels("1m")
        if s1 in _DIRECTIONS and s1 != direction:
            timing = "COUNTER_MOVE"
            reasons.append("La estructura de 1m se opone al contexto; se trata como posible retroceso, no como cambio de tendencia.")
        elif s1 == direction and p1 in _DIRECTIONS and p1 != direction:
            timing = "COUNTER_PRESSURE"
            reasons.append("La estructura de 1m sigue el contexto, pero la presión va en contra; posible rebote o pausa sin confirmar giro.")
        elif s1 == direction and p1 == direction:
            timing = "ALIGNED"
        else:
            timing = "NO_EXTRA_CONFIRMATION"
            reasons.append("1m no añade confirmación direccional.")

    # RSI/ADX are reported as context only; neither can create a signal.
    rsi = _number(by_interval["15m"]["indicators"].get("rsi_14"), "RSI 15m")
    if not Decimal("0") <= rsi <= Decimal("100"):
        raise MultiTimeframeCoordinationError("RSI 15m debe estar entre 0 y 100.")
    adx_raw = by_interval["15m"]["indicators"].get("adx_14")
    adx = None if adx_raw is None else _number(adx_raw, "ADX 15m")
    if adx is not None and not Decimal("0") <= adx <= Decimal("100"):
        raise MultiTimeframeCoordinationError("ADX 15m debe estar entre 0 y 100.")
    if rsi <= Decimal("30"):
        reasons.append("RSI 15m en zona de sobreventa: no constituye por sí solo una señal de giro.")
    if adx is not None and adx < Decimal("20"):
        reasons.append("ADX 15m bajo: fuerza direccional limitada.")

    if not reasons:
        reasons.append("Las temporalidades describen un contexto alineado; aún no existe evaluación de estrategia.")
    return {
        "symbol": symbol,
        "capture_id": capture_id,
        "status": "ANALYZED",
        "context": context,
        "opportunity_15m": opportunity,
        "confirmation_5m": confirmation,
        "timing_1m": timing,
        "rsi_15m": str(rsi),
        "adx_15m": None if adx is None else str(adx),
        "decision": "WAIT",
        "strategy_evaluation_enabled": False,
        "execution_authorized": False,
        "reasons": tuple(reasons),
    }
