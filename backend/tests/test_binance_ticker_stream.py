import asyncio
import json
import threading
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.services.binance_ticker_stream import BinanceTickerStream
from app.services.market_data_service import MarketQuote


class FakeMarketData:
    def __init__(self):
        self.payloads = []

    def ingest_binance_ticker(self, payload):
        self.payloads.append(payload)
        now = datetime.now(timezone.utc)
        return MarketQuote(
            symbol=payload["s"],
            provider="BINANCE_SPOT",
            bid_price=Decimal("100"),
            ask_price=Decimal("101"),
            last_price=Decimal("100.5"),
            source_event_at=now,
            received_at=now,
        )


class FakeSocket:
    def __init__(self, messages, stop_event):
        self.messages = list(messages)
        self.stop_event = stop_event

    async def recv(self):
        if not self.messages:
            self.stop_event.set()
            return "{}"
        return self.messages.pop(0)


class FakeConnection:
    def __init__(self, socket):
        self.socket = socket

    async def __aenter__(self):
        return self.socket

    async def __aexit__(self, exc_type, exc, tb):
        return False


def test_stream_subscribes_and_accepts_combined_ticker_event():
    async def scenario():
        stop = asyncio.Event()
        payload = {
            "e": "24hrTicker",
            "E": 1796414400000,
            "s": "BTCUSDT",
            "b": "65000.1",
            "a": "65000.2",
            "c": "65000.15",
        }
        socket = FakeSocket([json.dumps({"stream": "btcusdt@ticker", "data": payload})], stop)
        calls = []

        def connector(url, **kwargs):
            calls.append((url, kwargs))
            return FakeConnection(socket)

        market = FakeMarketData()
        stream = BinanceTickerStream(
            ["btcusdt"], market, connect_factory=connector
        )
        await stream.run_forever(stop)

        status = stream.status()
        assert calls[0][0] == (
            "wss://data-stream.binance.vision/stream?streams=btcusdt@ticker"
        )
        assert calls[0][1]["ping_interval"] == 20
        assert calls[0][1]["ping_timeout"] == 60
        assert market.payloads == [payload]
        assert status.connected is False
        assert status.received_messages == 1
        assert status.accepted_quotes == 1
        assert status.rejected_messages == 0
        assert status.last_message_at is not None
        assert set(status.last_message_at_by_symbol) == {"BTCUSDT"}
        assert status.last_message_at_by_symbol["BTCUSDT"] is not None

    asyncio.run(scenario())


def test_stream_rejects_unsubscribed_symbol_without_stopping():
    async def scenario():
        stop = asyncio.Event()
        invalid = {
            "e": "24hrTicker",
            "E": 1796414400000,
            "s": "ETHUSDT",
            "b": "2000",
            "a": "2001",
            "c": "2000.5",
        }
        socket = FakeSocket([json.dumps({"data": invalid})], stop)
        market = FakeMarketData()
        stream = BinanceTickerStream(
            ["BTCUSDT"], market,
            connect_factory=lambda url, **kwargs: FakeConnection(socket),
        )
        await stream.run_forever(stop)

        assert market.payloads == []
        assert stream.status().rejected_messages == 1
        assert stream.status().last_message_at is None
        assert "fuera de la suscripción" in stream.status().last_error

    asyncio.run(scenario())


def test_stream_validates_symbols_and_reconnect_policy():
    market = FakeMarketData()
    with pytest.raises(ValueError):
        BinanceTickerStream(["BTC/USDT"], market)
    with pytest.raises(ValueError):
        BinanceTickerStream(["BTCUSDT"], market, reconnect_initial=5, reconnect_max=2)


class HangingSocket:
    async def recv(self):
        await asyncio.Future()


def test_stream_reconnects_when_market_events_stop_arriving():
    async def scenario():
        stop = asyncio.Event()
        market = FakeMarketData()
        stream = BinanceTickerStream(
            ["BTCUSDT"],
            market,
            connect_factory=lambda url, **kwargs: FakeConnection(HangingSocket()),
            reconnect_initial=0.01,
            reconnect_max=0.02,
            message_timeout=0.01,
        )
        task = asyncio.create_task(stream.run_forever(stop))
        for _ in range(20):
            if stream.reconnects:
                break
            await asyncio.sleep(0.005)
        stop.set()
        await asyncio.wait_for(task, timeout=1)

        assert stream.status().reconnects >= 1
        assert "TimeoutError" in stream.status().last_error

    asyncio.run(scenario())


def test_stream_counts_non_object_json_as_rejected_message():
    async def scenario():
        stop = asyncio.Event()
        socket = FakeSocket(['["not", "an", "event"]'], stop)
        stream = BinanceTickerStream(
            ["BTCUSDT"],
            FakeMarketData(),
            connect_factory=lambda url, **kwargs: FakeConnection(socket),
        )
        await stream.run_forever(stop)
        assert stream.status().received_messages == 1
        assert stream.status().rejected_messages == 1
        assert "Formato de evento" in stream.status().last_error

    asyncio.run(scenario())


class CancellableSocket:
    def __init__(self):
        self.cancelled = asyncio.Event()

    async def recv(self):
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            self.cancelled.set()
            raise


def test_stream_cancels_pending_receive_on_task_shutdown():
    async def scenario():
        stop = asyncio.Event()
        socket = CancellableSocket()
        stream = BinanceTickerStream(
            ["BTCUSDT"],
            FakeMarketData(),
            connect_factory=lambda url, **kwargs: FakeConnection(socket),
        )
        task = asyncio.create_task(stream.run_forever(stop))
        for _ in range(100):
            if stream.connected:
                break
            await asyncio.sleep(0.001)
        assert stream.connected is True

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert socket.cancelled.is_set()
        assert stream.connected is False

    asyncio.run(scenario())



def test_new_connection_invalidates_previous_session_freshness_until_new_quote():
    async def scenario():
        stop = asyncio.Event()
        socket = FakeSocket(["{}"], stop)
        stream = BinanceTickerStream(
            ["BTCUSDT"],
            FakeMarketData(),
            connect_factory=lambda url, **kwargs: FakeConnection(socket),
        )
        # Simulate a recently accepted event from the previous connection.
        stream.last_message_at = datetime.now(timezone.utc)
        stream.last_message_at_by_symbol = {"BTCUSDT": stream.last_message_at}

        await stream.run_forever(stop)

        assert stream.status().connected is False
        assert stream.status().last_message_at is None
        assert stream.status().last_message_at_by_symbol == {}
        assert stream.status().accepted_quotes == 0
        assert stream.status().rejected_messages == 1

    asyncio.run(scenario())



def test_status_snapshot_waits_for_atomic_cross_thread_feed_state_update():
    stream = BinanceTickerStream(["BTCUSDT"], FakeMarketData())
    accepted_at = datetime.now(timezone.utc)
    reader_started = threading.Event()
    reader_finished = threading.Event()
    snapshots = []

    def read_status():
        reader_started.set()
        snapshots.append(stream.status())
        reader_finished.set()

    with stream._status_lock:
        # Simulate the writer publishing a new session while a synchronous
        # FastAPI worker attempts to read the status from another thread.
        stream.last_message_at = None
        stream.last_message_at_by_symbol = {}
        stream.connected = True
        reader = threading.Thread(target=read_status)
        reader.start()
        assert reader_started.wait(timeout=1)
        assert not reader_finished.wait(timeout=0.02)
        stream.last_message_at = accepted_at
        stream.last_message_at_by_symbol = {"BTCUSDT": accepted_at}

    reader.join(timeout=1)
    assert not reader.is_alive()
    assert reader_finished.is_set()
    snapshot = snapshots[0]
    assert snapshot.connected is True
    assert snapshot.last_message_at == accepted_at
    assert snapshot.last_message_at_by_symbol == {"BTCUSDT": accepted_at}
