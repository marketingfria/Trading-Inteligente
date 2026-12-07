from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.services.percent_price_evaluator import PercentPriceEvaluator

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


@dataclass
class Rule:
    symbol: str = "BTCUSDT"
    status: str = "APPROVED"
    validation_status: str = "VALIDATED"
    percent_price_multiplier_up: Decimal = Decimal("1.05")
    percent_price_multiplier_down: Decimal = Decimal("0.95")
    percent_price_avg_price_mins: int = 5


@dataclass
class Reference:
    symbol: str = "BTCUSDT"
    price: Decimal = Decimal("100")
    source: str = "BINANCE_AGG_TRADES_VWAP"
    interval_minutes: int | None = 5
    source_timestamp: datetime = NOW
    received_at: datetime = NOW


def test_accepts_inclusive_lower_and_upper_boundaries():
    evaluator = PercentPriceEvaluator()
    for price in (Decimal("95"), Decimal("105")):
        result = evaluator.evaluate(
            rule=Rule(), reference=Reference(), order_price=price, now=NOW
        )
        assert result.accepted is True
        assert result.reason == "WITHIN_PERCENT_PRICE"


@pytest.mark.parametrize("price", [Decimal("94.999"), Decimal("105.001")])
def test_rejects_prices_outside_inclusive_bounds(price):
    result = PercentPriceEvaluator().evaluate(
        rule=Rule(), reference=Reference(), order_price=price, now=NOW
    )
    assert result.accepted is False
    assert result.reason == "OUTSIDE_PERCENT_PRICE"
    assert result.lower_bound == Decimal("95.00")
    assert result.upper_bound == Decimal("105.00")


@pytest.mark.parametrize("price", [Decimal("0"), Decimal("-1"), Decimal("NaN"), 100])
def test_rejects_invalid_order_price(price):
    result = PercentPriceEvaluator().evaluate(
        rule=Rule(), reference=Reference(), order_price=price, now=NOW
    )
    assert result.reason == "ORDER_PRICE_INVALID"


def test_rejects_unapproved_or_unvalidated_rule():
    assert PercentPriceEvaluator().evaluate(
        rule=Rule(status="DRAFT"), reference=Reference(),
        order_price=Decimal("100"), now=NOW,
    ).reason == "RULE_NOT_APPROVED"
    assert PercentPriceEvaluator().evaluate(
        rule=Rule(validation_status="PENDING"), reference=Reference(),
        order_price=Decimal("100"), now=NOW,
    ).reason == "RULE_NOT_VALIDATED"


def test_rejects_symbol_and_interval_mismatch():
    evaluator = PercentPriceEvaluator()
    assert evaluator.evaluate(
        rule=Rule(), reference=Reference(symbol="ETHUSDT"),
        order_price=Decimal("100"), now=NOW,
    ).reason == "REFERENCE_SYMBOL_MISMATCH"
    assert evaluator.evaluate(
        rule=Rule(), reference=Reference(interval_minutes=1),
        order_price=Decimal("100"), now=NOW,
    ).reason == "REFERENCE_INTERVAL_MISMATCH"


def test_primary_reference_does_not_require_average_window():
    reference = Reference(
        source="BINANCE_REFERENCE_PRICE", interval_minutes=None
    )
    result = PercentPriceEvaluator().evaluate(
        rule=Rule(), reference=reference,
        order_price=Decimal("100"), now=NOW,
    )
    assert result.accepted is True


def test_zero_window_requires_last_trade_source():
    rule = Rule(percent_price_avg_price_mins=0)
    reference = Reference(
        source="BINANCE_LAST_TRADE", interval_minutes=0
    )
    assert PercentPriceEvaluator().evaluate(
        rule=rule, reference=reference,
        order_price=Decimal("100"), now=NOW,
    ).accepted is True
    assert PercentPriceEvaluator().evaluate(
        rule=rule, reference=Reference(),
        order_price=Decimal("100"), now=NOW,
    ).reason == "REFERENCE_INTERVAL_MISMATCH"
    wrong_zero_source = Reference(
        source="BINANCE_LAST_TRADE", interval_minutes=5
    )
    assert PercentPriceEvaluator().evaluate(
        rule=Rule(), reference=wrong_zero_source,
        order_price=Decimal("100"), now=NOW,
    ).reason == "REFERENCE_INTERVAL_MISMATCH"


def test_rejects_stale_and_future_reference():
    evaluator = PercentPriceEvaluator()
    stale = Reference(source_timestamp=NOW.replace(hour=11, minute=59))
    future = Reference(
        source_timestamp=NOW.replace(minute=1),
        received_at=NOW,
    )
    assert evaluator.evaluate(
        rule=Rule(), reference=stale, order_price=Decimal("100"), now=NOW
    ).reason == "REFERENCE_STALE"
    assert evaluator.evaluate(
        rule=Rule(), reference=future, order_price=Decimal("100"), now=NOW
    ).reason == "REFERENCE_SOURCE_IN_FUTURE"


def test_missing_reference_fails_closed():
    result = PercentPriceEvaluator().evaluate(
        rule=Rule(), reference=None, order_price=Decimal("100"), now=NOW
    )
    assert result.accepted is False
    assert result.reason == "REFERENCE_MISSING"


def test_rule_multiplier_order_and_invalid_values_fail_closed():
    evaluator = PercentPriceEvaluator()
    bad = Rule(percent_price_multiplier_down=Decimal("1.1"))
    result = evaluator.evaluate(
        rule=bad, reference=Reference(), order_price=Decimal("100"), now=NOW
    )
    assert result.reason == "RULE_PARAMETERS_INVALID"


def test_rejects_received_timestamp_in_future_and_invalid_timestamp_order():
    evaluator = PercentPriceEvaluator()
    received_future = Reference(received_at=NOW.replace(minute=1))
    result = evaluator.evaluate(
        rule=Rule(), reference=received_future,
        order_price=Decimal("100"), now=NOW,
    )
    assert result.reason == "REFERENCE_RECEIVED_IN_FUTURE"

    source_after_receive = Reference(
        source_timestamp=NOW.replace(minute=1),
        received_at=NOW,
    )
    result = evaluator.evaluate(
        rule=Rule(), reference=source_after_receive,
        order_price=Decimal("100"), now=NOW,
    )
    assert result.reason == "REFERENCE_SOURCE_IN_FUTURE"
