from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.services.binance_average_price_service import BinanceAveragePriceWindowMismatch
from app.services.percent_price_reference_selector import (
    PercentPriceReferenceSelectionError,
    PercentPriceReferenceSelector,
)

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


@dataclass
class RefCalculation:
    calculation_type: str = "ARITHMETIC_MEAN"
    bucket_count: int | None = 2
    bucket_width_ms: int | None = 1000
    external_calculation_id: int | None = None


@dataclass
class Ref:
    price: Decimal = Decimal("100")
    source_timestamp: datetime = NOW
    received_at: datetime = NOW
    calculation: RefCalculation = field(default_factory=RefCalculation)


@dataclass
class Average:
    price: Decimal = Decimal("99")
    interval_minutes: int = 5
    source_close_time: datetime = NOW
    received_at: datetime = NOW
    age_seconds: Decimal = Decimal("0")


@dataclass
class Trade:
    price: Decimal = Decimal("98")
    trade_id: int = 7
    source_timestamp: datetime = NOW
    received_at: datetime = NOW
    age_seconds: Decimal = Decimal("0")


@dataclass
class Vwap:
    price: Decimal = Decimal("97")
    interval_minutes: int = 5
    window_start: datetime = NOW
    window_end: datetime = NOW
    first_trade_time: datetime = NOW
    last_trade_time: datetime = NOW
    trade_count: int = 3
    base_quantity: Decimal = Decimal("2")
    quote_quantity: Decimal = Decimal("194")
    received_at: datetime = NOW


class Provider:
    def __init__(self, value=None, error=None):
        self.value, self.error, self.calls = value, error, []

    def get_reference(self, symbol):
        self.calls.append((symbol,))
        if self.error:
            raise self.error
        return self.value

    def get_last_trade(self, symbol):
        self.calls.append((symbol,))
        if self.error:
            raise self.error
        return self.value

    def get_average(self, symbol, required_interval_minutes):
        self.calls.append((symbol, required_interval_minutes))
        if self.error:
            raise self.error
        return self.value

    def get_vwap(self, symbol, required_interval_minutes):
        self.calls.append((symbol, required_interval_minutes))
        if self.error:
            raise self.error
        return self.value


class AverageProvider(Provider):
    def get_reference(self, symbol, *, required_interval_minutes):
        self.calls.append((symbol, required_interval_minutes))
        if self.error:
            raise self.error
        if self.value and self.value.interval_minutes != required_interval_minutes:
            raise BinanceAveragePriceWindowMismatch()
        return self.value


class VwapProvider(Provider):
    def get_reference(self, symbol, *, required_interval_minutes):
        self.calls.append((symbol, required_interval_minutes))
        if self.error:
            raise self.error
        return self.value


class LastProvider(Provider):
    def get_last_trade(self, symbol):
        return super().get_last_trade(symbol)


def test_reference_price_has_precedence_and_no_fallback_is_called():
    ref = Provider(Ref())
    avg, last, vwap = AverageProvider(Average()), LastProvider(Trade()), VwapProvider(Vwap())
    result = PercentPriceReferenceSelector(
        reference_provider=ref, average_provider=avg,
        last_trade_provider=last, trade_vwap_provider=vwap,
    ).get_reference("btcusdt", avg_price_mins=5)
    assert result.source == "BINANCE_REFERENCE_PRICE"
    assert result.price == Decimal("100")
    assert result.symbol == "BTCUSDT"
    assert avg.calls == last.calls == vwap.calls == []


def test_exact_average_is_used_when_reference_is_absent():
    avg = AverageProvider(Average())
    result = PercentPriceReferenceSelector(
        reference_provider=Provider(None), average_provider=avg,
        last_trade_provider=LastProvider(Trade()), trade_vwap_provider=VwapProvider(Vwap()),
    ).get_reference("BTCUSDT", avg_price_mins=5)
    assert result.source == "BINANCE_AVERAGE_PRICE"
    assert result.interval_minutes == 5
    assert result.price == Decimal("99")


def test_average_window_mismatch_falls_back_to_exact_trade_vwap():
    avg, vwap = AverageProvider(Average(interval_minutes=1)), VwapProvider(Vwap())
    result = PercentPriceReferenceSelector(
        reference_provider=Provider(None), average_provider=avg,
        last_trade_provider=LastProvider(Trade()), trade_vwap_provider=vwap,
    ).get_reference("BTCUSDT", avg_price_mins=5)
    assert result.source == "BINANCE_AGG_TRADES_VWAP"
    assert result.interval_minutes == 5
    assert result.metadata["trade_count"] == 3


def test_zero_window_uses_last_trade_without_average_or_vwap():
    avg, last, vwap = AverageProvider(Average()), LastProvider(Trade()), VwapProvider(Vwap())
    result = PercentPriceReferenceSelector(
        reference_provider=Provider(None), average_provider=avg,
        last_trade_provider=last, trade_vwap_provider=vwap,
    ).get_reference("BTCUSDT", avg_price_mins=0)
    assert result.source == "BINANCE_LAST_TRADE"
    assert result.price == Decimal("98")
    assert avg.calls == vwap.calls == []


def test_primary_reference_failure_fails_closed():
    selector = PercentPriceReferenceSelector(reference_provider=Provider(error=RuntimeError()))
    with pytest.raises(PercentPriceReferenceSelectionError):
        selector.get_reference("BTCUSDT", avg_price_mins=5)


def test_missing_all_usable_fallbacks_fails_closed():
    selector = PercentPriceReferenceSelector(
        reference_provider=Provider(None),
        average_provider=AverageProvider(error=RuntimeError()),
    )
    with pytest.raises(PercentPriceReferenceSelectionError):
        selector.get_reference("BTCUSDT", avg_price_mins=5)


@pytest.mark.parametrize("symbol,mins", [("", 1), ("BTCUSDT", -1), ("BTCUSDT", True)])
def test_invalid_selector_inputs_are_rejected(symbol, mins):
    selector = PercentPriceReferenceSelector(reference_provider=Provider(None))
    with pytest.raises(PercentPriceReferenceSelectionError):
        selector.get_reference(symbol, avg_price_mins=mins)
