"""User-triggered, read-only Binance Spot ticker snapshot for Android.

This is deliberately a one-shot request, not a background stream or trading loop.
It validates public market data and never creates orders or changes PAPER state.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
import re
from typing import Any
from urllib.parse import quote

_SYMBOL = re.compile(r"^[A-Z0-9]{5,20}$")
_BASE_URL = "wss://data-stream.binance.vision/stream?streams="
_MAX_AGE = timedelta(seconds=15)
_FUTURE_TOLERANCE = timedelta(seconds=3)
_TIMEOUT_SECONDS = 8.0


class MarketDataError(ValueError):
    """Raised when a public ticker cannot be safely accepted."""


def _positive_price(value: Any, name: str) -> Decimal:
    try:
        price = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise MarketDataError(f"Precio {name} inválido.") from exc
    if not price.is_finite() or price <= 0:
        raise MarketDataError(f"Precio {name} debe ser positivo y finito.")
    if price.as_tuple().exponent < -8 or len(price.as_tuple().digits) > 24:
        raise MarketDataError(f"Precio {name} supera la precisión admitida.")
    return price


def parse_ticker_message(
    raw_message: str,
    expected_symbol: str,
    *,
    received_at: datetime | None = None,
) -> dict[str, Any]:
    """Validate a Binance 24h ticker event and return JSON-safe exact prices."""
    symbol = expected_symbol.upper() if isinstance(expected_symbol, str) else ""
    if _SYMBOL.fullmatch(symbol) is None:
        raise MarketDataError("Símbolo Binance Spot inválido.")
    try:
        envelope = json.loads(raw_message)
    except (json.JSONDecodeError, TypeError) as exc:
        raise MarketDataError("Mensaje de mercado no es JSON válido.") from exc
    if not isinstance(envelope, dict):
        raise MarketDataError("Formato de evento no admitido.")
    payload = envelope.get("data", envelope)
    if not isinstance(payload, dict) or payload.get("e") != "24hrTicker":
        raise MarketDataError("Tipo de evento Binance no admitido.")
    if payload.get("s") != symbol:
        raise MarketDataError("El símbolo recibido no coincide con la consulta.")
    event_ms = payload.get("E")
    if isinstance(event_ms, bool) or not isinstance(event_ms, int) or event_ms <= 0:
        raise MarketDataError("Timestamp de mercado inválido.")

    source_at = datetime.fromtimestamp(event_ms / 1000, tz=timezone.utc)
    now = received_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise MarketDataError("El reloj local debe incluir zona horaria.")
    now = now.astimezone(timezone.utc)
    age = now - source_at
    if age < -_FUTURE_TOLERANCE:
        raise MarketDataError("El timestamp de mercado está demasiado adelantado.")
    if age > _MAX_AGE:
        raise MarketDataError("La cotización recibida está obsoleta.")

    bid = _positive_price(payload.get("b"), "bid")
    ask = _positive_price(payload.get("a"), "ask")
    last = _positive_price(payload.get("c"), "last")
    if bid > ask:
        raise MarketDataError("El bid no puede superar al ask.")

    return {
        "status": "FRESH",
        "provider": "BINANCE_SPOT",
        "symbol": symbol,
        "bid": format(bid, "f"),
        "ask": format(ask, "f"),
        "last": format(last, "f"),
        "source_event_at": source_at.isoformat(),
        "received_at": now.isoformat(),
        "age_ms": max(0, int(age.total_seconds() * 1000)),
    }


async def _fetch_once(symbol: str, connect_factory=None) -> dict[str, Any]:
    normalized = symbol.upper() if isinstance(symbol, str) else ""
    if _SYMBOL.fullmatch(normalized) is None:
        raise MarketDataError("Símbolo Binance Spot inválido.")
    if connect_factory is None:
        try:
            from websockets.asyncio.client import connect
        except ImportError as exc:
            raise MarketDataError("El cliente WebSocket no está disponible en esta versión.") from exc
        connect_factory = connect

    stream = quote(f"{normalized.lower()}@ticker", safe="@")
    url = _BASE_URL + stream
    try:
        async with connect_factory(
            url,
            ping_interval=20,
            ping_timeout=20,
            close_timeout=5,
            open_timeout=5,
            max_size=2**20,
        ) as websocket:
            raw = await asyncio.wait_for(websocket.recv(), timeout=_TIMEOUT_SECONDS)
    except asyncio.TimeoutError as exc:
        raise MarketDataError("Binance no respondió dentro del tiempo permitido.") from exc
    except MarketDataError:
        raise
    except Exception as exc:
        raise MarketDataError(f"No se pudo consultar Binance: {type(exc).__name__}.") from exc
    return parse_ticker_message(raw, normalized)


def fetch_public_ticker_json(symbol: str) -> str:
    """Blocking entry point intended to be called from an Android worker thread."""
    result = asyncio.run(_fetch_once(symbol))
    return json.dumps(result, separators=(",", ":"), sort_keys=True)
