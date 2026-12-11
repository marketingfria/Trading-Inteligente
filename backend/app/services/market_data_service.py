from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import re
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import MarketQuoteModel


_SYMBOL_PATTERN = re.compile(r"^[A-Z0-9]{5,20}$")


class MarketQuoteError(Exception):
    """Base error for invalid or unavailable market data."""


class InvalidMarketQuoteError(MarketQuoteError):
    pass


class StaleMarketQuoteError(MarketQuoteError):
    pass


class MarketQuoteUnavailableError(MarketQuoteError):
    pass


@dataclass(frozen=True)
class MarketQuote:
    symbol: str
    provider: str
    bid_price: Decimal
    ask_price: Decimal
    last_price: Decimal
    source_event_at: datetime
    received_at: datetime


class MarketDataService:
    """Validates and stores Binance public ticker events; no order execution."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        max_age: timedelta = timedelta(seconds=5),
        future_tolerance: timedelta = timedelta(seconds=2),
    ) -> None:
        if max_age <= timedelta(0) or future_tolerance < timedelta(0):
            raise ValueError("Las ventanas temporales deben ser válidas.")
        self._session_factory = session_factory
        self._max_age = max_age
        self._future_tolerance = future_tolerance

    def ingest_binance_ticker(
        self, payload: dict, received_at: datetime | None = None
    ) -> MarketQuote:
        now = self._utc(received_at or datetime.now(timezone.utc))
        try:
            if payload.get("e") != "24hrTicker":
                raise InvalidMarketQuoteError("Tipo de evento Binance no admitido.")
            symbol = payload["s"]
            if not isinstance(symbol, str) or not _SYMBOL_PATTERN.fullmatch(symbol):
                raise InvalidMarketQuoteError("Símbolo de mercado inválido.")
            event_ms = payload["E"]
            if isinstance(event_ms, bool) or not isinstance(event_ms, int) or event_ms <= 0:
                raise InvalidMarketQuoteError("Timestamp de evento inválido.")
            source_at = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=event_ms)
            bid = self._positive_decimal(payload["b"], "bid")
            ask = self._positive_decimal(payload["a"], "ask")
            last = self._positive_decimal(payload["c"], "last")
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            if isinstance(exc, InvalidMarketQuoteError):
                raise
            raise InvalidMarketQuoteError("Payload de mercado incompleto o inválido.") from exc

        if bid > ask:
            raise InvalidMarketQuoteError("El bid no puede superar al ask.")
        age = now - source_at
        if age < -self._future_tolerance:
            raise InvalidMarketQuoteError("El timestamp de mercado está en el futuro.")
        if age > self._max_age:
            raise StaleMarketQuoteError("La cotización recibida ya está obsoleta.")

        quote = MarketQuote(
            symbol=symbol, provider="BINANCE_SPOT",
            bid_price=bid, ask_price=ask, last_price=last,
            source_event_at=source_at, received_at=now,
        )
        with self._session_factory.begin() as session:
            existing = session.scalar(select(MarketQuoteModel).where(
                MarketQuoteModel.symbol == symbol,
                MarketQuoteModel.provider == "BINANCE_SPOT",
                MarketQuoteModel.source_event_at == source_at,
            ))
            if existing is None:
                session.add(MarketQuoteModel(
                    id=str(uuid4()), symbol=symbol, provider="BINANCE_SPOT",
                    bid_price=bid, ask_price=ask, last_price=last,
                    source_event_at=source_at, received_at=now,
                ))
                session.flush()
            elif (
                existing.bid_price != bid
                or existing.ask_price != ask
                or existing.last_price != last
            ):
                # The event timestamp is the persisted identity for a ticker
                # snapshot. An exact replay is idempotent; different prices
                # under the same identity are ambiguous and must not be
                # acknowledged as a fresh accepted quote by the stream.
                raise InvalidMarketQuoteError(
                    "Conflicto: el mismo evento de mercado contiene precios distintos."
                )
        return quote

    def get_latest_quote(
        self,
        symbol: str,
        now: datetime | None = None,
        *,
        session: Session | None = None,
    ) -> MarketQuote:
        """Return a fresh quote, optionally inside the caller's transaction.

        Passing the caller's session lets order evaluation read the quote and
        append its audit record in the same database transaction.
        """
        if not isinstance(symbol, str) or not _SYMBOL_PATTERN.fullmatch(symbol):
            raise InvalidMarketQuoteError("Símbolo de mercado inválido.")
        current = self._utc(now or datetime.now(timezone.utc))
        if session is not None:
            return self._get_latest_quote_in_session(session, symbol, current)
        with self._session_factory() as owned_session:
            return self._get_latest_quote_in_session(owned_session, symbol, current)

    def _get_latest_quote_in_session(
        self, session: Session, symbol: str, current: datetime
    ) -> MarketQuote:
        row = session.scalar(
            select(MarketQuoteModel)
            .where(
                MarketQuoteModel.symbol == symbol,
                MarketQuoteModel.provider == "BINANCE_SPOT",
            )
            .order_by(MarketQuoteModel.source_event_at.desc())
            .limit(1)
        )
        if row is None:
            raise MarketQuoteUnavailableError("No hay cotización almacenada.")
        source_at = self._utc(row.source_event_at)
        if current - source_at < -self._future_tolerance:
            raise InvalidMarketQuoteError("El timestamp almacenado está en el futuro.")
        if current - source_at > self._max_age:
            raise StaleMarketQuoteError("La última cotización está obsoleta.")
        return MarketQuote(
            symbol=row.symbol, provider=row.provider,
            bid_price=row.bid_price, ask_price=row.ask_price,
            last_price=row.last_price, source_event_at=source_at,
            received_at=self._utc(row.received_at),
        )

    @staticmethod
    def _positive_decimal(value, field: str) -> Decimal:
        try:
            number = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise InvalidMarketQuoteError(f"Precio {field} inválido.") from exc
        if not number.is_finite() or number <= 0:
            raise InvalidMarketQuoteError(f"Precio {field} debe ser positivo y finito.")
        parts = number.as_tuple()
        integer_digits = max(0, len(parts.digits) + parts.exponent)
        if parts.exponent < -8 or len(parts.digits) > 24 or integer_digits > 16:
            raise InvalidMarketQuoteError(
                f"Precio {field} supera la precisión Numeric(24,8) soportada."
            )
        return number

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

