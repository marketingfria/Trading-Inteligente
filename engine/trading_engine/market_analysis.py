"""Fail-closed market-data readiness gate for the Android PAPER dashboard.

This is a data-quality gate only. It does not calculate indicators, strategy
signals, risk approval, recommendations, orders, or execution permissions.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any


def evaluate_market_data_readiness(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Report whether a quote is suitable as input to a future analysis stage."""
    quote = snapshot.get("latest_quote")
    health = snapshot.get("feed_health") or {}
    reasons: list[str] = []

    if not isinstance(quote, dict):
        reasons.append("NO_VALID_QUOTE")
    else:
        if quote.get("status") != "FRESH":
            reasons.append("QUOTE_NOT_FRESH")
        age_ms = quote.get("age_ms")
        if isinstance(age_ms, bool) or not isinstance(age_ms, int) or age_ms < 0 or age_ms > 15000:
            reasons.append("QUOTE_AGE_OUT_OF_RANGE")
        try:
            bid = Decimal(str(quote["bid"]))
            ask = Decimal(str(quote["ask"]))
            last = Decimal(str(quote["last"]))
            if not all(value.is_finite() and value > 0 for value in (bid, ask, last)):
                reasons.append("INVALID_PRICE")
            elif bid > ask:
                reasons.append("CROSSED_MARKET")
        except (KeyError, InvalidOperation, TypeError, ValueError):
            reasons.append("INVALID_PRICE")

    if health.get("status") != "FRESH":
        reasons.append("FEED_NOT_HEALTHY")

    ready = not reasons
    return {
        "status": "DATA_READY" if ready else "BLOCKED",
        "can_evaluate_strategy": False,
        "recommendation": None,
        "execution_authorized": False,
        "reason_codes": reasons,
        "message": (
            "Cotización válida para una futura fase de análisis; todavía no hay estrategia activada."
            if ready
            else "Análisis bloqueado: los datos de mercado no cumplen las condiciones de seguridad."
        ),
    }
