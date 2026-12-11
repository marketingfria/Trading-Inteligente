from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.services.market_data_service import (
    InvalidMarketQuoteError,
    MarketDataService,
    MarketQuoteUnavailableError,
    StaleMarketQuoteError,
)


@pytest.fixture
def market_service():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    yield MarketDataService(factory, max_age=timedelta(seconds=5))
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def ticker(now, **overrides):
    payload = {
        "e": "24hrTicker",
        "E": int(now.timestamp() * 1000),
        "s": "BTCUSDT",
        "b": "65000.12000000",
        "a": "65000.13000000",
        "c": "65000.12500000",
    }
    payload.update(overrides)
    return payload


def test_ingests_and_reads_fresh_binance_quote_with_decimal_precision(market_service):
    now = datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)
    quote = market_service.ingest_binance_ticker(ticker(now), received_at=now)
    loaded = market_service.get_latest_quote("BTCUSDT", now=now)
    assert quote.provider == "BINANCE_SPOT"
    assert loaded.bid_price == Decimal("65000.12000000")
    assert loaded.ask_price == Decimal("65000.13000000")
    assert loaded.last_price == Decimal("65000.12500000")
    assert loaded.source_event_at == now


@pytest.mark.parametrize("bad_price", ["0", "-1", "NaN", "Infinity", "1.123456789", "10000000000000000", "not-a-price"])
def test_rejects_invalid_prices(market_service, bad_price):
    now = datetime.now(timezone.utc)
    with pytest.raises(InvalidMarketQuoteError):
        market_service.ingest_binance_ticker(
            ticker(now, b=bad_price), received_at=now
        )


def test_rejects_inverted_spread(market_service):
    now = datetime.now(timezone.utc)
    with pytest.raises(InvalidMarketQuoteError):
        market_service.ingest_binance_ticker(
            ticker(now, b="101", a="100"), received_at=now
        )


@pytest.mark.parametrize("symbol", ["", "btc/usdt", "BTC-USDT", "BTC USDT", "BTCUSDT" * 4])
def test_rejects_unsupported_symbol_format(market_service, symbol):
    now = datetime.now(timezone.utc)
    with pytest.raises(InvalidMarketQuoteError):
        market_service.ingest_binance_ticker(
            ticker(now, s=symbol), received_at=now
        )


def test_rejects_wrong_event_type_and_invalid_timestamp(market_service):
    now = datetime.now(timezone.utc)
    with pytest.raises(InvalidMarketQuoteError):
        market_service.ingest_binance_ticker(
            ticker(now, e="bookTicker"), received_at=now
        )
    with pytest.raises(InvalidMarketQuoteError):
        market_service.ingest_binance_ticker(
            ticker(now, E="not-a-timestamp"), received_at=now
        )


def test_rejects_future_timestamp_beyond_tolerance(market_service):
    now = datetime.now(timezone.utc)
    future = now + timedelta(seconds=3)
    with pytest.raises(InvalidMarketQuoteError):
        market_service.ingest_binance_ticker(
            ticker(future), received_at=now
        )


def test_rejects_stale_event_on_ingestion_and_stale_saved_quote(market_service):
    now = datetime.now(timezone.utc)
    with pytest.raises(StaleMarketQuoteError):
        market_service.ingest_binance_ticker(
            ticker(now - timedelta(seconds=6)), received_at=now
        )
    market_service.ingest_binance_ticker(ticker(now), received_at=now)
    with pytest.raises(StaleMarketQuoteError):
        market_service.get_latest_quote("BTCUSDT", now=now + timedelta(seconds=6))


def test_missing_quote_is_unavailable(market_service):
    with pytest.raises(MarketQuoteUnavailableError):
        market_service.get_latest_quote("BTCUSDT")


def test_duplicate_source_event_is_idempotent(market_service):
    now = datetime.now(timezone.utc)
    market_service.ingest_binance_ticker(ticker(now), received_at=now)
    market_service.ingest_binance_ticker(ticker(now), received_at=now)
    with market_service._session_factory() as session:
        from app.db.models import MarketQuoteModel
        assert session.query(MarketQuoteModel).count() == 1


def test_same_source_event_with_different_prices_is_rejected(market_service):
    now = datetime.now(timezone.utc)
    original = ticker(now)
    conflicting = ticker(
        now, b="65010.12000000", a="65010.13000000", c="65010.12500000"
    )

    market_service.ingest_binance_ticker(original, received_at=now)

    with pytest.raises(InvalidMarketQuoteError, match="mismo evento"):
        market_service.ingest_binance_ticker(conflicting, received_at=now)

    stored = market_service.get_latest_quote("BTCUSDT", now=now)
    assert stored.bid_price == Decimal("65000.12000000")
    assert stored.ask_price == Decimal("65000.13000000")
    assert stored.last_price == Decimal("65000.12500000")



def test_preserves_exact_millisecond_event_timestamp(market_service):
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    event_ms = 1_796_414_400_123
    source_at = epoch + timedelta(milliseconds=event_ms)
    quote = market_service.ingest_binance_ticker(
        ticker(source_at, E=event_ms), received_at=source_at
    )
    assert quote.source_event_at == source_at
    assert quote.source_event_at.microsecond == 123_000
