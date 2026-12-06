"""Strict public Binance Spot reference-price provider.

This adapter is intentionally isolated: it does not approve rules or evaluate
orders. It records the exchange reference price and its calculation metadata.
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


_BASE_URL = "https://data-api.binance.vision/api/v3"
_REFERENCE_ENDPOINT = f"{_BASE_URL}/referencePrice"
_CALCULATION_ENDPOINT = f"{_BASE_URL}/referencePrice/calculation"
_MAX_RESPONSE_BYTES = 16 * 1024
_SYMBOL = re.compile(r"^[A-Z0-9]{5,20}$")


class BinanceReferencePriceError(Exception):
    """Base error for unusable Binance reference-price data."""


class BinanceReferencePriceSourceError(BinanceReferencePriceError):
    """The public source could not be read or parsed safely."""


class BinanceReferencePriceStale(BinanceReferencePriceError):
    """The exchange reference timestamp is stale or too far in the future."""


@dataclass(frozen=True)
class BinanceReferencePriceCalculation:
    calculation_type: str
    bucket_count: int | None
    bucket_width_ms: int | None
    external_calculation_id: int | None


@dataclass(frozen=True)
class BinanceReferencePriceSnapshot:
    symbol: str
    price: Decimal
    source_timestamp: datetime
    received_at: datetime
    age_seconds: Decimal
    calculation: BinanceReferencePriceCalculation


class BinanceReferencePriceService:
    """Read Binance's symbol reference price; None means no active reference."""

    def __init__(
        self,
        *,
        reference_fetcher: Callable[[str], bytes] | None = None,
        calculation_fetcher: Callable[[str], bytes] | None = None,
        clock: Callable[[], datetime] | None = None,
        max_age: timedelta = timedelta(seconds=5),
        future_tolerance: timedelta = timedelta(seconds=2),
    ) -> None:
        if max_age <= timedelta(0) or future_tolerance < timedelta(0):
            raise ValueError("Las ventanas de frescura deben ser válidas.")
        self._reference_fetcher = reference_fetcher or self._fetch_reference
        self._calculation_fetcher = calculation_fetcher or self._fetch_calculation
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._max_age = max_age
        self._future_tolerance = future_tolerance

    def get_reference(self, symbol: str) -> BinanceReferencePriceSnapshot | None:
        normalized = symbol.strip().upper() if isinstance(symbol, str) else ""
        if not _SYMBOL.fullmatch(normalized):
            raise BinanceReferencePriceSourceError("El símbolo solicitado no tiene formato válido.")

        payload = self._read_payload(self._reference_fetcher, normalized, "referencePrice")
        # Binance documents -2043 when no reference price has ever been set.
        if payload.get("code") == -2043 and not isinstance(payload.get("code"), bool):
            return None
        if payload.get("symbol") != normalized or "referencePrice" not in payload:
            raise BinanceReferencePriceSourceError("Respuesta referencePrice sin símbolo/precio coherente.")

        raw_timestamp = payload.get("timestamp")
        if isinstance(raw_timestamp, bool) or not isinstance(raw_timestamp, int) or raw_timestamp <= 0:
            raise BinanceReferencePriceSourceError("Timestamp referencePrice ausente o inválido.")

        raw_price = payload.get("referencePrice")
        if raw_price is None:
            return None
        try:
            price = Decimal(str(raw_price))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise BinanceReferencePriceSourceError("Precio de referencia inválido.") from exc
        if not price.is_finite() or price <= 0:
            raise BinanceReferencePriceSourceError("El precio de referencia debe ser finito y positivo.")

        calculation_payload = self._read_payload(
            self._calculation_fetcher, normalized, "referencePrice/calculation"
        )
        calculation = self._parse_calculation(calculation_payload, normalized)

        received = self._utc(self._clock())
        try:
            source_time = datetime.fromtimestamp(
                raw_timestamp // 1000, tz=timezone.utc
            ) + timedelta(milliseconds=raw_timestamp % 1000)
        except (OverflowError, OSError, ValueError) as exc:
            raise BinanceReferencePriceSourceError(
                "Timestamp referencePrice fuera del rango de fechas admitido."
            ) from exc
        age = received - source_time
        if age < -self._future_tolerance or age > self._max_age:
            raise BinanceReferencePriceStale(
                "El precio de referencia es futuro o supera la frescura permitida."
            )

        return BinanceReferencePriceSnapshot(
            symbol=normalized,
            price=price,
            source_timestamp=source_time,
            received_at=received,
            age_seconds=Decimal(str(age.total_seconds())),
            calculation=calculation,
        )

    @classmethod
    def _read_payload(
        cls, fetcher: Callable[[str], bytes], symbol: str, source_name: str
    ) -> dict:
        try:
            raw = fetcher(symbol)
        except Exception as exc:
            raise BinanceReferencePriceSourceError(
                f"No se pudo consultar {source_name} público de Binance."
            ) from exc
        if not isinstance(raw, bytes) or not raw or len(raw) > _MAX_RESPONSE_BYTES:
            raise BinanceReferencePriceSourceError(
                f"Respuesta {source_name} vacía o demasiado grande."
            )
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BinanceReferencePriceSourceError(
                f"Binance devolvió JSON inválido para {source_name}."
            ) from exc
        if not isinstance(payload, dict):
            raise BinanceReferencePriceSourceError(
                f"Respuesta {source_name} con estructura inválida."
            )
        return payload

    @staticmethod
    def _parse_calculation(payload: dict, symbol: str) -> BinanceReferencePriceCalculation:
        if payload.get("symbol") != symbol:
            raise BinanceReferencePriceSourceError(
                "La metadata de cálculo no corresponde al símbolo solicitado."
            )
        kind = payload.get("calculationType")
        if kind == "ARITHMETIC_MEAN":
            count = payload.get("bucketCount")
            width = payload.get("bucketWidthMs")
            if (
                isinstance(count, bool) or not isinstance(count, int) or count <= 0
                or isinstance(width, bool) or not isinstance(width, int) or width <= 0
            ):
                raise BinanceReferencePriceSourceError(
                    "Configuración ARITHMETIC_MEAN incompleta o inválida."
                )
            return BinanceReferencePriceCalculation(kind, count, width, None)
        if kind == "EXTERNAL":
            external_id = payload.get("externalCalculationId")
            if (
                isinstance(external_id, bool)
                or not isinstance(external_id, int)
                or external_id < 0
            ):
                raise BinanceReferencePriceSourceError(
                    "externalCalculationId ausente o inválido."
                )
            return BinanceReferencePriceCalculation(kind, None, None, external_id)
        raise BinanceReferencePriceSourceError("Tipo de cálculo de referencia desconocido.")

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if not isinstance(value, datetime):
            raise BinanceReferencePriceSourceError("El reloj debe devolver datetime.")
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _fetch_from(endpoint: str, symbol: str) -> bytes:
        url = f"{endpoint}?{urlencode({'symbol': symbol})}"
        request = Request(
            url,
            headers={"Accept": "application/json", "User-Agent": "TradingInteligente-paper/1.0"},
        )
        try:
            with urlopen(request, timeout=10) as response:
                if response.status != 200:
                    raise BinanceReferencePriceSourceError(
                        f"HTTP inesperado de Binance: {response.status}."
                    )
                body = response.read(_MAX_RESPONSE_BYTES + 1)
        except (URLError, TimeoutError, OSError) as exc:
            raise BinanceReferencePriceSourceError(
                "Error de red consultando referencia pública Binance Spot."
            ) from exc
        if len(body) > _MAX_RESPONSE_BYTES:
            raise BinanceReferencePriceSourceError("Respuesta de Binance demasiado grande.")
        return body

    @classmethod
    def _fetch_reference(cls, symbol: str) -> bytes:
        return cls._fetch_from(_REFERENCE_ENDPOINT, symbol)

    @classmethod
    def _fetch_calculation(cls, symbol: str) -> bytes:
        return cls._fetch_from(_CALCULATION_ENDPOINT, symbol)


binance_reference_price_service = BinanceReferencePriceService()
