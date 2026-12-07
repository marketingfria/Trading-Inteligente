"""Exact-window trade VWAP provider for Binance Spot PERCENT_PRICE fallback.

Uses public aggregate trades and paginates by aggregate trade ID. It fails closed
if the complete requested interval cannot be collected. It is not wired into
order evaluation or rule approval.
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


_ENDPOINT = "https://data-api.binance.vision/api/v3/aggTrades"
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_PAGE_SIZE = 1000
_SYMBOL = re.compile(r"^[A-Z0-9]{5,20}$")


class BinanceTradeVwapError(Exception):
    """Base error for unusable trade-window VWAP data."""


class BinanceTradeVwapSourceError(BinanceTradeVwapError):
    """The public aggregate-trade source could not be read safely."""


class BinanceTradeVwapIncomplete(BinanceTradeVwapError):
    """The provider could not prove that the requested window was complete."""


@dataclass(frozen=True)
class BinanceTradeVwapSnapshot:
    symbol: str
    price: Decimal
    interval_minutes: int
    window_start: datetime
    window_end: datetime
    first_trade_time: datetime
    last_trade_time: datetime
    trade_count: int
    base_quantity: Decimal
    quote_quantity: Decimal
    received_at: datetime


class BinanceTradeVwapService:
    """Calculate volume-weighted price over an exact rolling minute window."""

    def __init__(
        self,
        *,
        fetcher: Callable[[str, int, int | None], bytes] | None = None,
        clock: Callable[[], datetime] | None = None,
        page_size: int = _PAGE_SIZE,
        max_pages: int = 100,
    ) -> None:
        if page_size < 1 or page_size > _PAGE_SIZE or max_pages < 1:
            raise ValueError("Límites de paginación inválidos.")
        self._fetcher = fetcher or self._fetch
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._page_size = page_size
        self._max_pages = max_pages

    def get_reference(
        self, symbol: str, *, required_interval_minutes: int
    ) -> BinanceTradeVwapSnapshot:
        normalized = symbol.strip().upper() if isinstance(symbol, str) else ""
        if (
            not _SYMBOL.fullmatch(normalized)
            or isinstance(required_interval_minutes, bool)
            or not isinstance(required_interval_minutes, int)
            or required_interval_minutes <= 0
            or required_interval_minutes > 1440
        ):
            raise BinanceTradeVwapSourceError("Símbolo o ventana VWAP no válida.")
        received = self._utc(self._clock())
        end_ms = self._to_ms(received)
        start_ms = end_ms - required_interval_minutes * 60_000
        pages = 0
        next_id = None
        seen_ids = set()
        weighted_quote = Decimal("0")
        total_base = Decimal("0")
        count = 0
        first_time = None
        last_time = None
        last_id = None
        complete = False

        while pages < self._max_pages:
            try:
                raw = self._fetcher(normalized, start_ms if next_id is None else next_id, end_ms if next_id is None else None)
            except Exception as exc:
                raise BinanceTradeVwapSourceError(
                    "No se pudo consultar la ventana de operaciones agregadas de Binance."
                ) from exc
            trades = self._parse_page(raw)
            pages += 1
            if not trades:
                complete = True
                break

            for trade in trades:
                agg_id = trade.get("a")
                raw_price, raw_qty, raw_time = trade.get("p"), trade.get("q"), trade.get("T")
                if (
                    isinstance(agg_id, bool) or not isinstance(agg_id, int) or agg_id < 0
                    or isinstance(raw_time, bool) or not isinstance(raw_time, int) or raw_time <= 0
                ):
                    raise BinanceTradeVwapSourceError("ID o timestamp de operación agregado inválido.")
                if (
                    agg_id in seen_ids
                    or (last_id is not None and agg_id <= last_id)
                    or (last_time is not None and raw_time < self._to_ms(last_time))
                ):
                    raise BinanceTradeVwapSourceError("IDs o timestamps de operaciones no monotónicos.")
                try:
                    price, qty = Decimal(str(raw_price)), Decimal(str(raw_qty))
                except (InvalidOperation, ValueError, TypeError) as exc:
                    raise BinanceTradeVwapSourceError("Precio o cantidad agregada inválida.") from exc
                if not price.is_finite() or price <= 0 or not qty.is_finite() or qty <= 0:
                    raise BinanceTradeVwapSourceError("Precio y cantidad deben ser finitos y positivos.")
                if raw_time < start_ms or raw_time > end_ms:
                    raise BinanceTradeVwapSourceError("La respuesta contiene operaciones fuera de la ventana solicitada.")
                trade_time = self._from_ms(raw_time)
                if first_time is None:
                    first_time = trade_time
                last_time = trade_time
                weighted_quote += price * qty
                total_base += qty
                count += 1
                seen_ids.add(agg_id)
                last_id = agg_id

            if complete:
                break
            if len(trades) < self._page_size:
                complete = True
                break
            if last_id is None:
                raise BinanceTradeVwapIncomplete("No se pudo avanzar la paginación.")
            next_id = last_id + 1

        if not complete:
            raise BinanceTradeVwapIncomplete("Se alcanzó el límite de páginas sin completar la ventana.")
        if count == 0 or total_base <= 0 or first_time is None or last_time is None:
            raise BinanceTradeVwapIncomplete("No hay operaciones para calcular el VWAP de la ventana.")
        price = weighted_quote / total_base
        if not price.is_finite() or price <= 0:
            raise BinanceTradeVwapSourceError("El VWAP calculado no es finito y positivo.")
        return BinanceTradeVwapSnapshot(
            symbol=normalized,
            price=price,
            interval_minutes=required_interval_minutes,
            window_start=self._from_ms(start_ms),
            window_end=self._from_ms(end_ms),
            first_trade_time=first_time,
            last_trade_time=last_time,
            trade_count=count,
            base_quantity=total_base,
            quote_quantity=weighted_quote,
            received_at=received,
        )

    @staticmethod
    def _parse_page(raw: bytes) -> list:
        if not isinstance(raw, bytes) or not raw or len(raw) > _MAX_RESPONSE_BYTES:
            raise BinanceTradeVwapSourceError("Página de operaciones vacía o demasiado grande.")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BinanceTradeVwapSourceError("Binance devolvió JSON inválido para aggTrades.") from exc
        if not isinstance(payload, list) or len(payload) > _PAGE_SIZE:
            raise BinanceTradeVwapSourceError("Estructura o tamaño de página aggTrades inválido.")
        if any(not isinstance(item, dict) for item in payload):
            raise BinanceTradeVwapSourceError("Registro aggTrades con estructura inválida.")
        return payload

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if not isinstance(value, datetime):
            raise BinanceTradeVwapSourceError("El reloj debe devolver datetime.")
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _to_ms(value: datetime) -> int:
        return int(value.timestamp() * 1000)

    @staticmethod
    def _from_ms(value: int) -> datetime:
        try:
            return datetime.fromtimestamp(value // 1000, tz=timezone.utc) + timedelta(
                milliseconds=value % 1000
            )
        except (OverflowError, OSError, ValueError) as exc:
            raise BinanceTradeVwapSourceError("Timestamp aggTrades fuera de rango.") from exc

    @staticmethod
    def _fetch(symbol: str, start_or_from_id: int, end_time: int | None) -> bytes:
        params = {"symbol": symbol, "limit": _PAGE_SIZE}
        if end_time is None:
            params["fromId"] = start_or_from_id
        else:
            params["startTime"] = start_or_from_id
            params["endTime"] = end_time
        url = f"{_ENDPOINT}?{urlencode(params)}"
        request = Request(
            url,
            headers={"Accept": "application/json", "User-Agent": "TradingInteligente-paper/1.0"},
        )
        try:
            with urlopen(request, timeout=10) as response:
                if response.status != 200:
                    raise BinanceTradeVwapSourceError(
                        f"HTTP inesperado de Binance: {response.status}."
                    )
                body = response.read(_MAX_RESPONSE_BYTES + 1)
        except (URLError, TimeoutError, OSError) as exc:
            raise BinanceTradeVwapSourceError(
                "Error de red consultando aggTrades de Binance Spot."
            ) from exc
        if len(body) > _MAX_RESPONSE_BYTES:
            raise BinanceTradeVwapSourceError("Página aggTrades supera el tamaño permitido.")
        return body


binance_trade_vwap_service = BinanceTradeVwapService()
