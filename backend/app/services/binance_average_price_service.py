"""Strict Binance Spot average-price reference provider.

This adapter is deliberately not wired into order evaluation yet. It only
returns a reference when Binance reports the exact requested averaging window
and the source timestamp is fresh.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
from typing import Callable
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


_ENDPOINT = "https://api.binance.com/api/v3/avgPrice"
_MAX_RESPONSE_BYTES = 16 * 1024


class BinanceAveragePriceError(Exception):
    """Base error for unusable Binance average-price references."""


class BinanceAveragePriceSourceError(BinanceAveragePriceError):
    """The public source could not be read or parsed safely."""


class BinanceAveragePriceWindowMismatch(BinanceAveragePriceError):
    """Binance's averaging interval differs from the filter requirement."""


class BinanceAveragePriceStale(BinanceAveragePriceError):
    """The reference timestamp is stale or too far in the future."""


@dataclass(frozen=True)
class BinanceAveragePriceSnapshot:
    symbol: str
    price: Decimal
    interval_minutes: int
    source_close_time: datetime
    received_at: datetime
    age_seconds: Decimal


class BinanceAveragePriceService:
    """Fetch exact-window average price; never substitutes lastPrice or 24h VWAP."""

    def __init__(
        self,
        *,
        fetcher: Callable[[str], bytes] | None = None,
        clock: Callable[[], datetime] | None = None,
        max_age: timedelta = timedelta(seconds=10),
        future_tolerance: timedelta = timedelta(seconds=2),
    ) -> None:
        if max_age <= timedelta(0) or future_tolerance < timedelta(0):
            raise ValueError("Las ventanas de frescura deben ser válidas.")
        self._fetcher = fetcher or self._fetch
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._max_age = max_age
        self._future_tolerance = future_tolerance

    def get_reference(
        self, symbol: str, *, required_interval_minutes: int
    ) -> BinanceAveragePriceSnapshot:
        normalized = symbol.strip().upper() if isinstance(symbol, str) else ""
        if (
            not normalized
            or len(normalized) > 32
            or not normalized.isalnum()
            or isinstance(required_interval_minutes, bool)
            or not isinstance(required_interval_minutes, int)
            or required_interval_minutes <= 0
        ):
            raise BinanceAveragePriceSourceError("Símbolo o intervalo requerido no válido.")

        try:
            raw = self._fetcher(normalized)
        except BinanceAveragePriceError:
            raise
        except Exception as exc:
            raise BinanceAveragePriceSourceError(
                "No se pudo consultar el promedio público de Binance."
            ) from exc
        if not isinstance(raw, bytes) or not raw or len(raw) > _MAX_RESPONSE_BYTES:
            raise BinanceAveragePriceSourceError("Respuesta de promedio vacía o demasiado grande.")

        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BinanceAveragePriceSourceError("Binance devolvió JSON inválido.") from exc
        if not isinstance(payload, dict):
            raise BinanceAveragePriceSourceError("Respuesta de promedio con estructura inválida.")

        interval = payload.get("mins")
        if isinstance(interval, bool) or not isinstance(interval, int) or interval <= 0:
            raise BinanceAveragePriceSourceError("Binance no devolvió un intervalo válido.")
        if interval != required_interval_minutes:
            raise BinanceAveragePriceWindowMismatch(
                "El intervalo de Binance no coincide exactamente con avgPriceMins."
            )

        raw_close_time = payload.get("closeTime")
        if isinstance(raw_close_time, bool) or not isinstance(raw_close_time, int) or raw_close_time <= 0:
            raise BinanceAveragePriceSourceError("Timestamp closeTime ausente o inválido.")
        try:
            price = Decimal(str(payload.get("price")))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise BinanceAveragePriceSourceError("Precio promedio inválido.") from exc
        if not price.is_finite() or price <= 0:
            raise BinanceAveragePriceSourceError("Precio promedio debe ser finito y positivo.")

        received = self._utc(self._clock())
        try:
            source_time = datetime.fromtimestamp(
                raw_close_time // 1000, tz=timezone.utc
            ) + timedelta(milliseconds=raw_close_time % 1000)
        except (OverflowError, OSError, ValueError) as exc:
            raise BinanceAveragePriceSourceError(
                "Timestamp closeTime fuera del rango de fechas admitido."
            ) from exc
        age = received - source_time
        if age < -self._future_tolerance or age > self._max_age:
            raise BinanceAveragePriceStale(
                "El timestamp del precio promedio es futuro o demasiado antiguo."
            )

        return BinanceAveragePriceSnapshot(
            symbol=normalized,
            price=price,
            interval_minutes=interval,
            source_close_time=source_time,
            received_at=received,
            age_seconds=Decimal(str(age.total_seconds())),
        )

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if not isinstance(value, datetime):
            raise BinanceAveragePriceSourceError("El reloj debe devolver datetime.")
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _fetch(symbol: str) -> bytes:
        url = f"{_ENDPOINT}?{urlencode({'symbol': symbol})}"
        request = Request(
            url,
            headers={"Accept": "application/json", "User-Agent": "TradingInteligente-paper/1.0"},
        )
        try:
            with urlopen(request, timeout=10) as response:
                if response.status != 200:
                    raise BinanceAveragePriceSourceError(
                        f"HTTP inesperado de Binance: {response.status}."
                    )
                body = response.read(_MAX_RESPONSE_BYTES + 1)
        except (URLError, TimeoutError, OSError) as exc:
            raise BinanceAveragePriceSourceError(
                "Error de red consultando el promedio Binance Spot."
            ) from exc
        if len(body) > _MAX_RESPONSE_BYTES:
            raise BinanceAveragePriceSourceError("Respuesta de Binance demasiado grande.")
        return body


binance_average_price_service = BinanceAveragePriceService()
