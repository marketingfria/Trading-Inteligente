"""Health checks for read-only market quotes; never authorizes order execution."""
from datetime import datetime, timezone

from app.services.market_data_service import (
    InvalidMarketQuoteError,
    MarketDataService,
    MarketQuoteError,
    StaleMarketQuoteError,
)


class MarketDataHealthService:
    """Builds per-symbol freshness diagnostics from persisted market snapshots."""

    def __init__(self, market_data: MarketDataService, max_age_seconds: float = 5.0):
        if max_age_seconds <= 0:
            raise ValueError("max_age_seconds debe ser positivo.")
        self.market_data = market_data
        self.max_age_seconds = max_age_seconds

    def inspect(
        self,
        symbols: list[str] | tuple[str, ...],
        *,
        enabled: bool,
        connected: bool,
        feed_active: bool,
        last_message_at: datetime | None = None,
        last_message_at_by_symbol: dict[str, datetime] | None = None,
        now: datetime | None = None,
    ) -> dict:
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        current = current.astimezone(timezone.utc)

        last_message_age_seconds = None
        feed_message_stale = False
        feed_message_from_future = False
        if last_message_at is not None:
            message_time = last_message_at
            if message_time.tzinfo is None:
                message_time = message_time.replace(tzinfo=timezone.utc)
            message_time = message_time.astimezone(timezone.utc)
            message_age = (current - message_time).total_seconds()
            last_message_age_seconds = round(max(0.0, message_age), 3)
            feed_message_stale = message_age > self.max_age_seconds
            # Permit at most two seconds of clock skew, matching ingestion policy.
            feed_message_from_future = message_age < -2.0

        if not enabled:
            overall = "DISABLED"
        elif not feed_active:
            overall = "FEED_STOPPED"
        elif not connected:
            overall = "DISCONNECTED"
        elif last_message_at is None:
            overall = "WAITING_FOR_DATA"
        else:
            overall = "HEALTHY"

        results = []
        for symbol in symbols:
            symbol_message_at = (
                last_message_at_by_symbol.get(symbol)
                if last_message_at_by_symbol is not None else last_message_at
            )
            symbol_message_age = None
            if symbol_message_at is not None:
                message_time = symbol_message_at
                if message_time.tzinfo is None:
                    message_time = message_time.replace(tzinfo=timezone.utc)
                symbol_message_age = (
                    current - message_time.astimezone(timezone.utc)
                ).total_seconds()

            item = {
                "symbol": symbol,
                "status": "DISABLED" if not enabled else "UNAVAILABLE",
                "source_event_at": None,
                "age_seconds": None,
                "feed_message_at": symbol_message_at.isoformat() if symbol_message_at else None,
                "feed_message_age_seconds": (
                    round(max(0.0, symbol_message_age), 3)
                    if symbol_message_age is not None else None
                ),
                "bid_price": None,
                "ask_price": None,
                "last_price": None,
            }
            if enabled:
                try:
                    quote = self.market_data.get_latest_quote(symbol, now=current)
                    age = max(0.0, (current - quote.source_event_at).total_seconds())
                    item.update({
                        "status": "FRESH" if age <= self.max_age_seconds else "STALE",
                        "source_event_at": quote.source_event_at.isoformat(),
                        "age_seconds": round(age, 3),
                        "bid_price": str(quote.bid_price),
                        "ask_price": str(quote.ask_price),
                        "last_price": str(quote.last_price),
                    })
                    # A stored quote from a previous connection session is not
                    # fresh for this session, even while its storage TTL remains valid.
                    if last_message_at_by_symbol is not None:
                        if symbol_message_age is None:
                            item["status"] = "WAITING_FOR_DATA"
                        elif symbol_message_age < -2.0:
                            item["status"] = "INVALID"
                        elif symbol_message_age > self.max_age_seconds:
                            item["status"] = "STALE"
                except StaleMarketQuoteError:
                    item["status"] = "STALE"
                except InvalidMarketQuoteError:
                    item["status"] = "INVALID"
                except MarketQuoteError:
                    item["status"] = "UNAVAILABLE"
                except Exception:
                    # Fail closed: database or unexpected service failures are not healthy.
                    item["status"] = "ERROR"
            results.append(item)

        # Feed lifecycle and feed-message freshness have precedence over stored
        # snapshots: a fresh old snapshot must not hide a stalled live feed.
        if enabled:
            if not feed_active:
                overall = "FEED_STOPPED"
            elif not connected:
                overall = "DISCONNECTED"
            elif last_message_at is None:
                overall = "WAITING_FOR_DATA"
            elif not results:
                overall = "MISCONFIGURED"
            elif feed_message_stale or feed_message_from_future:
                overall = "DEGRADED"
            elif any(row["status"] in {"STALE", "INVALID", "ERROR", "UNAVAILABLE"} for row in results):
                overall = "DEGRADED"
            elif any(row["status"] == "WAITING_FOR_DATA" for row in results):
                overall = "WAITING_FOR_DATA"
            elif any(row["status"] != "FRESH" for row in results):
                overall = "WAITING_FOR_DATA"
            else:
                overall = "HEALTHY"

        return {
            "status": overall,
            "enabled": enabled,
            "feed_active": feed_active,
            "connected": connected,
            "last_message_at": last_message_at.isoformat() if last_message_at else None,
            "last_message_age_seconds": last_message_age_seconds,
            "symbols": results,
            "execution_authorized": False,
        }
