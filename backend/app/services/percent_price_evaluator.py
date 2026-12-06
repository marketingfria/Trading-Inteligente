"""Pure, fail-closed evaluator for Binance PERCENT_PRICE paper checks.

This module does not persist data, create orders, reserve exposure, or execute trades.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.services.percent_price_reference_selector import PercentPriceReferenceSnapshot


@dataclass(frozen=True)
class PercentPriceEvaluation:
    accepted: bool
    reason: str
    reference_price: Decimal | None
    lower_bound: Decimal | None
    upper_bound: Decimal | None
    source: str | None
    evaluated_at: datetime


class PercentPriceEvaluator:
    """Evaluate an order price against an approved rule and fresh reference."""

    _REFERENCE_SOURCE = "BINANCE_REFERENCE_PRICE"
    _WINDOW_SOURCES = {
        "BINANCE_AVERAGE_PRICE",
        "BINANCE_AGG_TRADES_VWAP",
    }

    def __init__(
        self,
        *,
        max_reference_age: timedelta = timedelta(seconds=10),
        future_tolerance: timedelta = timedelta(seconds=2),
    ) -> None:
        if max_reference_age <= timedelta(0) or future_tolerance < timedelta(0):
            raise ValueError("Las ventanas temporales deben ser válidas.")
        self._max_reference_age = max_reference_age
        self._future_tolerance = future_tolerance

    def evaluate(
        self,
        *,
        rule,
        reference: PercentPriceReferenceSnapshot | None,
        order_price: Decimal,
        now: datetime | None = None,
    ) -> PercentPriceEvaluation:
        evaluated_at = self._utc(now or datetime.now(timezone.utc))

        def blocked(reason: str) -> PercentPriceEvaluation:
            return PercentPriceEvaluation(
                False, reason, None, None, None,
                getattr(reference, "source", None), evaluated_at,
            )

        if rule is None or getattr(rule, "status", None) != "APPROVED":
            return blocked("RULE_NOT_APPROVED")
        if getattr(rule, "validation_status", None) != "VALIDATED":
            return blocked("RULE_NOT_VALIDATED")

        up = getattr(rule, "percent_price_multiplier_up", None)
        down = getattr(rule, "percent_price_multiplier_down", None)
        interval = getattr(rule, "percent_price_avg_price_mins", None)
        if (
            not self._positive_decimal(up)
            or not self._positive_decimal(down)
            or down > up
            or isinstance(interval, bool)
            or not isinstance(interval, int)
            or interval < 0
        ):
            return blocked("RULE_PARAMETERS_INVALID")

        if not self._positive_decimal(order_price):
            return blocked("ORDER_PRICE_INVALID")
        if reference is None:
            return blocked("REFERENCE_MISSING")
        if getattr(reference, "symbol", None) != getattr(rule, "symbol", None):
            return blocked("REFERENCE_SYMBOL_MISMATCH")
        price = getattr(reference, "price", None)
        if not self._positive_decimal(price):
            return blocked("REFERENCE_PRICE_INVALID")

        source = getattr(reference, "source", None)
        if source == self._REFERENCE_SOURCE:
            if getattr(reference, "interval_minutes", None) is not None:
                return blocked("REFERENCE_INTERVAL_INVALID")
        elif source in self._WINDOW_SOURCES:
            if interval == 0 or getattr(reference, "interval_minutes", None) != interval:
                return blocked("REFERENCE_INTERVAL_MISMATCH")
        elif source == "BINANCE_LAST_TRADE":
            if interval != 0 or getattr(reference, "interval_minutes", None) != 0:
                return blocked("REFERENCE_INTERVAL_MISMATCH")
        else:
            return blocked("REFERENCE_SOURCE_UNSUPPORTED")

        try:
            source_time = self._utc(reference.source_timestamp)
            received_at = self._utc(reference.received_at)
        except (AttributeError, TypeError, ValueError):
            return blocked("REFERENCE_TIMESTAMP_INVALID")

        if received_at - evaluated_at > self._future_tolerance:
            return blocked("REFERENCE_RECEIVED_IN_FUTURE")
        age = evaluated_at - source_time
        if age < -self._future_tolerance:
            return blocked("REFERENCE_SOURCE_IN_FUTURE")
        if age > self._max_reference_age:
            return blocked("REFERENCE_STALE")
        if source_time - received_at > self._future_tolerance:
            return blocked("REFERENCE_TIMESTAMP_ORDER_INVALID")

        lower = price * down
        upper = price * up
        accepted = lower <= order_price <= upper
        return PercentPriceEvaluation(
            accepted=accepted,
            reason="WITHIN_PERCENT_PRICE" if accepted else "OUTSIDE_PERCENT_PRICE",
            reference_price=price,
            lower_bound=lower,
            upper_bound=upper,
            source=source,
            evaluated_at=evaluated_at,
        )

    @staticmethod
    def _positive_decimal(value) -> bool:
        return isinstance(value, Decimal) and value.is_finite() and value > 0

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if not isinstance(value, datetime):
            raise ValueError("Se requiere datetime.")
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


percent_price_evaluator = PercentPriceEvaluator()
