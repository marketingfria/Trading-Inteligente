from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.services.market_data_health_service import MarketDataHealthService
from app.services.market_data_service import (
    MarketQuote,
    MarketQuoteUnavailableError,
    StaleMarketQuoteError,
)


NOW = datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)


class QuoteSource:
    def __init__(self, quote=None, error=None):
        self.quote = quote
        self.error = error

    def get_latest_quote(self, symbol, now=None):
        if self.error:
            raise self.error
        if self.quote is None:
            raise MarketQuoteUnavailableError("missing")
        return self.quote


def fresh_quote():
    return MarketQuote(
        symbol="BTCUSDT",
        provider="BINANCE_SPOT",
        bid_price=Decimal("100"),
        ask_price=Decimal("101"),
        last_price=Decimal("100.5"),
        source_event_at=NOW - timedelta(seconds=2),
        received_at=NOW - timedelta(seconds=2),
    )


def test_reports_fresh_quote_and_does_not_authorize_execution():
    result = MarketDataHealthService(QuoteSource(fresh_quote())).inspect(
        ["BTCUSDT"], enabled=True, connected=True, feed_active=True,
        last_message_at=NOW, now=NOW,
    )
    assert result["status"] == "HEALTHY"
    assert result["symbols"][0]["status"] == "FRESH"
    assert result["symbols"][0]["age_seconds"] == 2
    assert result["last_message_age_seconds"] == 0
    assert result["execution_authorized"] is False


def test_reports_missing_and_stale_quotes_as_degraded():
    missing = MarketDataHealthService(QuoteSource()).inspect(
        ["BTCUSDT"], enabled=True, connected=True, feed_active=True,
        last_message_at=NOW, now=NOW,
    )
    stale = MarketDataHealthService(QuoteSource(error=StaleMarketQuoteError())).inspect(
        ["BTCUSDT"], enabled=True, connected=True, feed_active=True,
        last_message_at=NOW, now=NOW,
    )
    assert missing["status"] == "DEGRADED"
    assert missing["symbols"][0]["status"] == "UNAVAILABLE"
    assert stale["status"] == "DEGRADED"
    assert stale["symbols"][0]["status"] == "STALE"


def test_disabled_feed_never_queries_quote_source():
    class ExplodingSource:
        def get_latest_quote(self, symbol, now=None):
            raise AssertionError("disabled feed must not query quotes")

    result = MarketDataHealthService(ExplodingSource()).inspect(
        ["BTCUSDT"], enabled=False, connected=False, feed_active=False, now=NOW,
    )
    assert result["status"] == "DISABLED"
    assert result["symbols"][0]["status"] == "DISABLED"
    assert result["execution_authorized"] is False


def test_waits_when_feed_connected_but_no_message_received():
    result = MarketDataHealthService(QuoteSource()).inspect(
        ["BTCUSDT"], enabled=True, connected=True, feed_active=True, now=NOW,
    )
    assert result["status"] == "WAITING_FOR_DATA"


def test_reports_feed_stopped_separately():
    result = MarketDataHealthService(QuoteSource()).inspect(
        ["BTCUSDT"], enabled=True, connected=False, feed_active=False,
        last_message_at=NOW, now=NOW,
    )
    assert result["status"] == "FEED_STOPPED"


def test_disconnected_feed_takes_precedence_over_stored_fresh_quote():
    result = MarketDataHealthService(QuoteSource(fresh_quote())).inspect(
        ["BTCUSDT"], enabled=True, connected=False, feed_active=True,
        last_message_at=NOW, now=NOW,
    )
    assert result["status"] == "DISCONNECTED"
    assert result["symbols"][0]["status"] == "FRESH"
    assert result["execution_authorized"] is False


def test_enabled_feed_without_symbols_is_misconfigured():
    result = MarketDataHealthService(QuoteSource()).inspect(
        [], enabled=True, connected=True, feed_active=True,
        last_message_at=NOW, now=NOW,
    )
    assert result["status"] == "MISCONFIGURED"


def test_unexpected_quote_source_error_is_degraded_without_leaking_details():
    result = MarketDataHealthService(QuoteSource(error=RuntimeError("secret db detail"))).inspect(
        ["BTCUSDT"], enabled=True, connected=True, feed_active=True,
        last_message_at=NOW, now=NOW,
    )
    assert result["status"] == "DEGRADED"
    assert result["symbols"][0]["status"] == "ERROR"
    assert "secret db detail" not in str(result)


def test_stale_feed_message_degrades_health_even_with_a_fresh_stored_quote():
    result = MarketDataHealthService(QuoteSource(fresh_quote())).inspect(
        ["BTCUSDT"], enabled=True, connected=True, feed_active=True,
        last_message_at=NOW - timedelta(seconds=10), now=NOW,
    )
    assert result["status"] == "DEGRADED"
    assert result["last_message_age_seconds"] == 10
    assert result["symbols"][0]["status"] == "FRESH"
    assert result["execution_authorized"] is False


def test_feed_message_far_in_future_degrades_health():
    result = MarketDataHealthService(QuoteSource(fresh_quote())).inspect(
        ["BTCUSDT"], enabled=True, connected=True, feed_active=True,
        last_message_at=NOW + timedelta(seconds=3), now=NOW,
    )
    assert result["status"] == "DEGRADED"
    assert result["last_message_age_seconds"] == 0
    assert result["execution_authorized"] is False


def test_each_symbol_requires_a_quote_accepted_in_current_feed_session():
    result = MarketDataHealthService(QuoteSource(fresh_quote())).inspect(
        ["BTCUSDT", "ETHUSDT"],
        enabled=True,
        connected=True,
        feed_active=True,
        last_message_at=NOW,
        last_message_at_by_symbol={"BTCUSDT": NOW},
        now=NOW,
    )

    assert result["symbols"][0]["status"] == "FRESH"
    assert result["symbols"][1]["status"] == "WAITING_FOR_DATA"
    assert result["status"] == "WAITING_FOR_DATA"
    assert result["execution_authorized"] is False


def test_symbol_with_stale_session_message_is_not_reported_fresh():
    result = MarketDataHealthService(QuoteSource(fresh_quote())).inspect(
        ["BTCUSDT"],
        enabled=True,
        connected=True,
        feed_active=True,
        last_message_at=NOW,
        last_message_at_by_symbol={"BTCUSDT": NOW - timedelta(seconds=10)},
        now=NOW,
    )

    assert result["symbols"][0]["status"] == "STALE"
    assert result["status"] == "DEGRADED"
    assert result["execution_authorized"] is False
