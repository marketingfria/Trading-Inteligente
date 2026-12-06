"""Strict last-trade provider for Binance Spot avgPriceMins=0 fallback.

This component is read-only and isolated. It does not evaluate orders or approve
trading rules. The returned trade timestamp is retained for auditability.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
import re
from typing import Callable
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


_ENDPOINT = "https://api.binance.com/api/v3/trades"
_MAX_RESPONSE_BYTES = 16 * 1024
_SYMBOL = re.compile(r"^[A-Z0-9]{5,20}$")


class BinanceLastTradeError(Exception):
    """Base error for unusable last-trade data."""


class BinanceLastTradeSourceError(BinanceLastTradeError):
    """The public source could not be read or parsed safely."""


class BinanceLastTradeStale(BinanceLastTradeError):
    """The latest trade timestamp is stale or too far in the future."""


@dataclass(frozen=True)
class BinanceLastTradeSnapshot:
    symbol: str
    price: Decimal
    trade_id: int
    source_timestamp: datetime
    received_at: datetime
    age_seconds: Decimal


class BinanceLastTradeService:
    """Fetch the most recent public trade; never substitutes ticker lastPrice."""

    def __init__(
        self,
        *,
        fetcher: Callable[[str], bytes] | None = None,
        clock: Callable[[], datetime] | None = None,
        max_age: timedelta = timedelta(seconds=5),
        future_tolerance: timedelta = timedelta(seconds=2),
    ) -> None:
        if max_age <= timedelta(0) or future_tolerance < timedelta(0):
            raise ValueError("Las ventanas de frescura deben ser válidas.")
        self._fetcher = fetcher or self._fetch
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._max_age = max_age
        self._future_tolerance = future_tolerance

    def get_last_trade(self, symbol: str) -> BinanceLastTradeSnapshot:
        normalized = symbol.strip().upper() if isinstance(symbol, str) else ""
        if not _SYMBOL.fullmatch(normalized):
            raise BinanceLastTradeSourceError("El símbolo solicitado no tiene formato válido.")
        try:
            raw = self._fetcher(normalized)
        except Exception as exc:
            raise BinanceLastTradeSourceError(
                "No se pudo consultar la última operación pública de Binance."
            ) from exc
        if not isinstance(raw, bytes) or not raw or len(raw) > _MAX_RESPONSE_BYTES:
            raise BinanceLastTradeSourceError("Respuesta de operaciones vacía o demasiado grande.")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BinanceLastTradeSourceError("Binance devolvió JSON inválido.") from exc
        if not isinstance(payload, list) or len(payload) != 1 or not isinstance(payload[0], dict):
            raise BinanceLastTradeSourceError("Binance no devolvió exactamente una operación.")
        trade = payload[0]
        trade_id = trade.get("id")
        raw_time = trade.get("time")
        if (
            isinstance(trade_id, bool) or not isinstance(trade_id, int) or trade_id < 0
            or isinstance(raw_time, bool) or not isinstance(raw_time, int) or raw_time <= 0
        ):
            raise BinanceLastTradeSourceError("Identificador o timestamp de operación inválido.")
        try:
            price = Decimal(str(trade.get("price")))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise BinanceLastTradeSourceError("Precio de última operación inválido.") from exc
        if not price.is_finite() or price <= 0:
            raise BinanceLastTradeSourceError("El precio de última operación debe ser positivo y finito.")
        received = self._utc(self._clock())
        try:
            source_time = datetime.fromtimestamp(
                raw_time // 1000, tz=timezone.utc
            ) + timedelta(milliseconds=raw_time % 1000)
        except (OverflowError, OSError, ValueError) as exc:
            raise BinanceLastTradeSourceError("Timestamp de operación fuera de rango.") from exc
        age = received - source_time
        if age < -self._future_tolerance or age > self._max_age:
            raise BinanceLastTradeStale("La última operación es futura o demasiado antigua.")
        return BinanceLastTradeSnapshot(
            symbol=normalized,
            price=price,
            trade_id=trade_id,
            source_timestamp=source_time,
            received_at=received,
            age_seconds=Decimal(str(age.total_seconds())),
        )

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if not isinstance(value, datetime):
            raise BinanceLastTradeSourceError("El reloj debe devolver datetime.")
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _fetch(symbol: str) -> bytes:
        url = f"{_ENDPOINT}?{urlencode({'symbol': symbol, 'limit': 1})}"
        request = Request(
            url,
            headers={"Accept": "application/json", "User-Agent": "TradingInteligente-paper/1.0"},
        )
        try:
            with urlopen(request, timeout=10) as response:
                if response.status != 200:
                    raise BinanceLastTradeSourceError(
                        f"HTTP inesperado de Binance: {response.status}."
                    )
                body = response.read(_MAX_RESPONSE_BYTES + 1)
        except (URLError, TimeoutError, OSError) as exc:
            raise BinanceLastTradeSourceError(
                "Error de red consultando operaciones públicas Binance Spot."
            ) from exc
        if len(body) > _MAX_RESPONSE_BYTES:
            raise BinanceLastTradeSourceError("Respuesta de Binance demasiado grande.")
        return body


binance_last_trade_service = BinanceLastTradeService()
