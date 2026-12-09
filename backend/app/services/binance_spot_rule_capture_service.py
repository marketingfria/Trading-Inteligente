"""Read-only Binance Spot exchange-info capture into unapproved paper-rule drafts.

The adapter never approves rules, creates orders, or enables execution. It rejects
filters that the current paper validator cannot faithfully represent.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re
from typing import Callable
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import PaperTradingRuleModel
from app.services.paper_trading_rule_approval_service import (
    PaperTradingRuleApprovalService,
    TradingRuleSnapshot,
)


_SYMBOL = re.compile(r"^[A-Z0-9]{5,20}$")
_ENDPOINT = "https://api.binance.com/api/v3/exchangeInfo"
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_SUPPORTED_IGNORED_FILTERS = {
    "MARKET_LOT_SIZE",
    "ICEBERG_PARTS",
    "MAX_NUM_ALGO_ORDERS",
    "MAX_NUM_ICEBERG_ORDERS",
    "MAX_NUM_ORDER_LISTS",
    "TRAILING_DELTA",
    "MAX_NUM_ORDER_AMENDS",
}


class BinanceRuleCaptureError(Exception):
    """Base error for exchange-info capture and validation."""


class BinanceRuleSourceError(BinanceRuleCaptureError):
    pass


class BinanceRuleSymbolUnavailableError(BinanceRuleCaptureError):
    pass


class BinanceRuleUnsupportedFilterError(BinanceRuleCaptureError):
    pass


@dataclass(frozen=True)
class BinanceRuleCaptureResult:
    symbol: str
    quote_currency: str
    response_sha256: str
    captured_at: datetime
    rule: TradingRuleSnapshot
    created: bool


class BinanceSpotRuleCaptureService:
    """Capture one symbol from Binance public Spot exchangeInfo as a DRAFT."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        approval_service: PaperTradingRuleApprovalService | None = None,
        fetcher: Callable[[str], bytes] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if session_factory is None:
            raise ValueError("Se requiere una fábrica de sesiones para capturar reglas de Binance.")
        self._session_factory = session_factory
        self._approval_service = (
            approval_service
            if approval_service is not None
            else PaperTradingRuleApprovalService(session_factory)
        )
        self._fetcher = fetcher or self._fetch
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def capture_symbol(self, symbol: str) -> BinanceRuleCaptureResult:
        normalized = symbol.strip().upper() if isinstance(symbol, str) else ""
        if not _SYMBOL.fullmatch(normalized):
            raise BinanceRuleSourceError("El símbolo solicitado no tiene formato válido.")

        try:
            raw = self._fetcher(normalized)
        except Exception as exc:
            raise BinanceRuleSourceError("No se pudo consultar exchangeInfo público.") from exc
        if not isinstance(raw, bytes) or not raw or len(raw) > _MAX_RESPONSE_BYTES:
            raise BinanceRuleSourceError("La respuesta de exchangeInfo está vacía o supera el límite.")

        digest = sha256(raw).hexdigest()
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BinanceRuleSourceError("Binance devolvió JSON inválido.") from exc

        symbol_row = self._select_symbol(payload, normalized)
        filters = self._parse_filters(symbol_row.get("filters"))
        captured_at = self._utc(self._clock())
        source_reference = f"{_ENDPOINT}?{urlencode({'symbol': normalized})}#sha256={digest}"

        with self._session_factory() as session:
            existing = session.scalar(
                select(PaperTradingRuleModel).where(
                    PaperTradingRuleModel.symbol == normalized,
                    PaperTradingRuleModel.quote_currency == "USDT",
                    PaperTradingRuleModel.provider == "BINANCE_SPOT",
                    PaperTradingRuleModel.source_reference == source_reference,
                    PaperTradingRuleModel.status == "DRAFT",
                )
            )
            if existing is not None:
                return BinanceRuleCaptureResult(
                    symbol=normalized,
                    quote_currency="USDT",
                    response_sha256=digest,
                    captured_at=self._utc(existing.captured_at),
                    rule=self._approval_service._snapshot(existing),
                    created=False,
                )

        try:
            rule = self._approval_service.create_draft(
                symbol=normalized,
                quote_currency="USDT",
                base_asset=symbol_row["baseAsset"],
                provider="BINANCE_SPOT",
                source_reference=source_reference,
                captured_at=captured_at,
                validation_status="PENDING" if "percent_price_avg_price_mins" in filters else "VALIDATED",
                **filters,
            )
        except Exception as exc:
            # Two workers can both miss the initial lookup. The unique
            # market/version constraint arbitrates the insert; after the
            # losing transaction rolls back, recover the exact same-source
            # DRAFT instead of surfacing a false capture failure.
            with self._session_factory() as session:
                concurrent = session.scalar(
                    select(PaperTradingRuleModel).where(
                        PaperTradingRuleModel.symbol == normalized,
                        PaperTradingRuleModel.quote_currency == "USDT",
                        PaperTradingRuleModel.provider == "BINANCE_SPOT",
                        PaperTradingRuleModel.source_reference == source_reference,
                        PaperTradingRuleModel.status == "DRAFT",
                    )
                )
                if concurrent is not None:
                    return BinanceRuleCaptureResult(
                        symbol=normalized,
                        quote_currency="USDT",
                        response_sha256=digest,
                        captured_at=self._utc(concurrent.captured_at),
                        rule=self._approval_service._snapshot(concurrent),
                        created=False,
                    )
            raise BinanceRuleCaptureError("No se pudo persistir el borrador de reglas.") from exc

        return BinanceRuleCaptureResult(
            symbol=normalized,
            quote_currency="USDT",
            response_sha256=digest,
            captured_at=captured_at,
            rule=rule,
            created=True,
        )

    @staticmethod
    def _select_symbol(payload: object, requested_symbol: str) -> dict:
        if not isinstance(payload, dict) or not isinstance(payload.get("symbols"), list):
            raise BinanceRuleSourceError("La respuesta no contiene la colección symbols.")
        matches = [
            row for row in payload["symbols"]
            if isinstance(row, dict) and row.get("symbol") == requested_symbol
        ]
        if len(matches) != 1:
            raise BinanceRuleSymbolUnavailableError(
                "El símbolo no existe o aparece duplicado en exchangeInfo."
            )
        row = matches[0]
        if row.get("status") != "TRADING":
            raise BinanceRuleSymbolUnavailableError("El símbolo no está en estado TRADING.")
        base_asset = row.get("baseAsset")
        quote_asset = row.get("quoteAsset")
        if (
            not isinstance(base_asset, str)
            or not re.fullmatch(r"[A-Z0-9]{2,20}", base_asset)
            or base_asset == "USDT"
            or quote_asset != "USDT"
        ):
            raise BinanceRuleSymbolUnavailableError(
                "exchangeInfo no proporciona una identidad base/quote válida para Spot USDT."
            )
        if row.get("isSpotTradingAllowed") is False:
            raise BinanceRuleSymbolUnavailableError("Binance no permite Spot para este símbolo.")
        permissions = row.get("permissions")
        if isinstance(permissions, list) and permissions and "SPOT" not in permissions:
            raise BinanceRuleSymbolUnavailableError("El símbolo no declara permiso SPOT.")
        return row

    @classmethod
    def _parse_filters(cls, raw_filters: object) -> dict[str, object]:
        if not isinstance(raw_filters, list):
            raise BinanceRuleSourceError("La lista filters no existe o no es válida.")

        relevant: dict[str, dict] = {}
        for item in raw_filters:
            if not isinstance(item, dict) or not isinstance(item.get("filterType"), str):
                raise BinanceRuleSourceError("Se encontró un filtro mal formado.")
            kind = item["filterType"]
            if kind in {"PRICE_FILTER", "LOT_SIZE", "MIN_NOTIONAL", "NOTIONAL", "PERCENT_PRICE"}:
                if kind in relevant:
                    raise BinanceRuleSourceError(f"Filtro duplicado: {kind}.")
                relevant[kind] = item
            elif kind in _SUPPORTED_IGNORED_FILTERS:
                continue
            else:
                raise BinanceRuleUnsupportedFilterError(
                    f"Filtro no soportado por el validador paper: {kind}."
                )

        required = {"PRICE_FILTER", "LOT_SIZE"}
        if not required.issubset(relevant):
            raise BinanceRuleSourceError("Faltan PRICE_FILTER o LOT_SIZE.")
        notional_filters = [
            relevant[k] for k in ("MIN_NOTIONAL", "NOTIONAL") if k in relevant
        ]
        if not notional_filters:
            raise BinanceRuleSourceError("Falta MIN_NOTIONAL o NOTIONAL.")

        price = relevant["PRICE_FILTER"]
        lot = relevant["LOT_SIZE"]
        tick_size = cls._positive_decimal(price.get("tickSize"), "tickSize")
        min_price = cls._positive_decimal(price.get("minPrice"), "minPrice", allow_zero=True)
        max_price = cls._positive_decimal(price.get("maxPrice"), "maxPrice", allow_zero=True)
        if max_price > 0 and min_price > max_price:
            raise BinanceRuleSourceError("PRICE_FILTER contiene límites incoherentes.")
        step_size = cls._positive_decimal(lot.get("stepSize"), "stepSize")
        min_quantity = cls._positive_decimal(lot.get("minQty"), "minQty")
        max_quantity = cls._positive_decimal(lot.get("maxQty"), "maxQty")
        if max_quantity < min_quantity:
            raise BinanceRuleSourceError("LOT_SIZE contiene límites incoherentes.")

        minimums = [
            cls._positive_decimal(row.get("minNotional"), "minNotional")
            for row in notional_filters
        ]
        if "NOTIONAL" in relevant:
            max_notional = cls._positive_decimal(
                relevant["NOTIONAL"].get("maxNotional"), "maxNotional",
                allow_zero=True,
            )
            if max_notional > 0:
                raise BinanceRuleUnsupportedFilterError(
                    "NOTIONAL.maxNotional no está representado por el modelo actual."
                )

        values = (tick_size, min_price, max_price, step_size, min_quantity, max_quantity, *minimums)
        if any(value.as_tuple().exponent < -8 for value in values):
            raise BinanceRuleSourceError("Un filtro supera la precisión decimal soportada (8 decimales).")

        percent_price: dict[str, object] = {}
        if "PERCENT_PRICE" in relevant:
            percent = relevant["PERCENT_PRICE"]
            multiplier_up = cls._positive_decimal(percent.get("multiplierUp"), "multiplierUp")
            multiplier_down = cls._positive_decimal(percent.get("multiplierDown"), "multiplierDown")
            avg_price_mins = percent.get("avgPriceMins")
            if (
                isinstance(avg_price_mins, bool)
                or not isinstance(avg_price_mins, int)
                or avg_price_mins < 0
            ):
                raise BinanceRuleSourceError("PERCENT_PRICE.avgPriceMins inválido.")
            if any(value.as_tuple().exponent < -8 for value in (multiplier_up, multiplier_down)):
                raise BinanceRuleSourceError("PERCENT_PRICE supera la precisión decimal soportada.")
            percent_price = {
                "percent_price_multiplier_up": multiplier_up,
                "percent_price_multiplier_down": multiplier_down,
                "percent_price_avg_price_mins": avg_price_mins,
            }

        return {
            "tick_size": tick_size,
            "min_price": min_price if min_price > 0 and max_price > 0 else None,
            "max_price": max_price if min_price > 0 and max_price > 0 else None,
            "step_size": step_size,
            "min_quantity": min_quantity,
            "max_quantity": max_quantity,
            "min_notional": max(minimums),
            **percent_price,
        }

    @staticmethod
    def _positive_decimal(value: object, field: str, *, allow_zero: bool = False) -> Decimal:
        try:
            if isinstance(value, bool) or value is None:
                raise InvalidOperation
            parsed = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise BinanceRuleSourceError(f"Filtro decimal inválido: {field}.") from exc
        if not parsed.is_finite() or (parsed < 0 if allow_zero else parsed <= 0):
            raise BinanceRuleSourceError(f"Filtro decimal no válido: {field}.")
        return parsed

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if not isinstance(value, datetime):
            raise BinanceRuleSourceError("El reloj de captura no devolvió datetime.")
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _fetch(symbol: str) -> bytes:
        url = f"{_ENDPOINT}?{urlencode({'symbol': symbol})}"
        request = Request(url, headers={"Accept": "application/json", "User-Agent": "TradingInteligente-paper/1.0"})
        try:
            with urlopen(request, timeout=10) as response:
                if response.status != 200:
                    raise BinanceRuleSourceError(f"HTTP inesperado de Binance: {response.status}.")
                body = response.read(_MAX_RESPONSE_BYTES + 1)
        except (URLError, TimeoutError, OSError) as exc:
            raise BinanceRuleSourceError("Error de red consultando Binance Spot.") from exc
        if len(body) > _MAX_RESPONSE_BYTES:
            raise BinanceRuleSourceError("Respuesta de Binance demasiado grande.")
        return body
