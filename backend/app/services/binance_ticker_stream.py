"""Read-only Binance Spot ticker stream with bounded reconnects.

This module never submits orders or changes paper-order state.
"""
import asyncio
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Callable
from urllib.parse import quote

import websockets

from app.services.market_data_service import (
    InvalidMarketQuoteError,
    MarketDataService,
    MarketQuoteError,
)


@dataclass(frozen=True)
class MarketFeedStatus:
    connected: bool
    subscribed_symbols: tuple[str, ...]
    received_messages: int
    accepted_quotes: int
    rejected_messages: int
    reconnects: int
    last_message_at: datetime | None
    last_message_at_by_symbol: dict[str, datetime]
    last_error: str | None


class BinanceTickerStream:
    """Consumes public @ticker streams and passes events to MarketDataService."""

    BASE_URL = "wss://data-stream.binance.vision/stream?streams="

    def __init__(
        self,
        symbols: list[str] | tuple[str, ...],
        market_data: MarketDataService,
        connect_factory: Callable[..., Any] | None = None,
        reconnect_initial: float = 1.0,
        reconnect_max: float = 30.0,
        message_timeout: float = 10.0,
    ) -> None:
        normalized = tuple(sorted({s.upper() for s in symbols if isinstance(s, str)}))
        if not normalized or any(
            not s.isascii() or not s.isalnum() or not 5 <= len(s) <= 20
            for s in normalized
        ):
            raise ValueError("Se requiere una lista válida de símbolos Binance Spot.")
        if reconnect_initial <= 0 or reconnect_max < reconnect_initial:
            raise ValueError("La política de reconexión no es válida.")
        if message_timeout <= 0:
            raise ValueError("El tiempo máximo sin mensajes debe ser positivo.")
        self.symbols = normalized
        self.market_data = market_data
        self._connect = connect_factory or websockets.connect
        self._reconnect_initial = reconnect_initial
        self._reconnect_max = reconnect_max
        self._message_timeout = message_timeout
        self._status_lock = Lock()
        self.connected = False
        self.received_messages = 0
        self.accepted_quotes = 0
        self.rejected_messages = 0
        self.reconnects = 0
        self.last_message_at: datetime | None = None
        self.last_message_at_by_symbol: dict[str, datetime] = {}
        self.last_error: str | None = None

    @property
    def url(self) -> str:
        streams = "/".join(f"{symbol.lower()}@ticker" for symbol in self.symbols)
        return self.BASE_URL + quote(streams, safe="/@")

    def status(self) -> MarketFeedStatus:
        # The FastAPI status/health routes are synchronous and may run in a
        # worker thread while the asyncio stream task updates these fields.
        # Take one coherent snapshot rather than reading a mixture of states.
        with self._status_lock:
            return MarketFeedStatus(
                connected=self.connected,
                subscribed_symbols=self.symbols,
                received_messages=self.received_messages,
                accepted_quotes=self.accepted_quotes,
                rejected_messages=self.rejected_messages,
                reconnects=self.reconnects,
                last_message_at=self.last_message_at,
                last_message_at_by_symbol=dict(self.last_message_at_by_symbol),
                last_error=self.last_error,
            )

    async def run_forever(self, stop_event: asyncio.Event) -> None:
        """Run until stop_event is set; failures trigger bounded exponential retry."""
        delay = self._reconnect_initial
        while not stop_event.is_set():
            try:
                async with self._connect(
                    self.url,
                    ping_interval=20,
                    ping_timeout=60,
                    close_timeout=10,
                    open_timeout=10,
                    max_size=2**20,
                ) as websocket:
                    # Invalidate the previous session before publishing the new
                    # connection as active; health readers must never see connected
                    # together with the prior session's freshness timestamps.
                    with self._status_lock:
                        self.last_message_at = None
                        self.last_message_at_by_symbol = {}
                        self.connected = True
                        self.last_error = None
                    delay = self._reconnect_initial
                    await self._consume(websocket, stop_event)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                with self._status_lock:
                    self.last_error = f"{type(exc).__name__}: {exc}"[:300]
            finally:
                with self._status_lock:
                    self.connected = False

            if stop_event.is_set():
                break
            with self._status_lock:
                self.reconnects += 1
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass
            delay = min(delay * 2, self._reconnect_max)

    async def _consume(self, websocket: Any, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            receive_task = asyncio.create_task(websocket.recv())
            stop_task = asyncio.create_task(stop_event.wait())
            try:
                done, pending = await asyncio.wait(
                    {receive_task, stop_task},
                    timeout=self._message_timeout,
                    return_when=asyncio.FIRST_COMPLETED,
                )
            except BaseException:
                for task in (receive_task, stop_task):
                    if not task.done():
                        task.cancel()
                await asyncio.gather(receive_task, stop_task, return_exceptions=True)
                raise
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            if not done:
                raise TimeoutError("No se recibieron eventos de mercado dentro del plazo.")
            if stop_task in done and stop_event.is_set():
                return

            raw_message = receive_task.result()
            with self._status_lock:
                self.received_messages += 1
            try:
                envelope = json.loads(raw_message)
                if not isinstance(envelope, dict):
                    raise InvalidMarketQuoteError("Formato de evento no admitido.")
                payload = envelope.get("data", envelope)
                if not isinstance(payload, dict):
                    raise InvalidMarketQuoteError("Formato de evento no admitido.")
                symbol = payload.get("s")
                if symbol not in self.symbols:
                    raise InvalidMarketQuoteError("Símbolo fuera de la suscripción.")
                self.market_data.ingest_binance_ticker(payload)
                # Publish acceptance and its freshness marker together so a
                # concurrent health reader cannot observe a partial update.
                accepted_at = datetime.now(timezone.utc)
                with self._status_lock:
                    self.accepted_quotes += 1
                    self.last_message_at = accepted_at
                    self.last_message_at_by_symbol[symbol] = accepted_at
                    self.last_error = None
            except (json.JSONDecodeError, TypeError, MarketQuoteError, ValueError) as exc:
                with self._status_lock:
                    self.rejected_messages += 1
                    self.last_error = f"{type(exc).__name__}: {exc}"[:300]
