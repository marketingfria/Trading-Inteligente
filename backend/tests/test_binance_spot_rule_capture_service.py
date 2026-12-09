import json
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select, func

from app.db.base import Base
from app.db.models import PaperTradingRuleModel
from app.db.session import create_database_runtime
from app.services.binance_spot_rule_capture_service import (
    BinanceRuleSourceError,
    BinanceRuleSymbolUnavailableError,
    BinanceRuleUnsupportedFilterError,
    BinanceSpotRuleCaptureService,
)


@pytest.fixture
def isolated_database(tmp_path):
    runtime = create_database_runtime(
        f"sqlite:///{tmp_path / 'binance-rule-capture.sqlite3'}"
    )
    Base.metadata.create_all(bind=runtime.engine)
    try:
        yield runtime
    finally:
        runtime.dispose()


def _payload(symbol="BTCUSDT", **overrides):
    row = {
        "symbol": symbol,
        "status": "TRADING",
        "baseAsset": "BTC",
        "quoteAsset": "USDT",
        "isSpotTradingAllowed": True,
        "permissions": ["SPOT"],
        "filters": [
            {"filterType": "PRICE_FILTER", "minPrice": "0.01000000", "maxPrice": "1000000.00000000", "tickSize": "0.01000000"},
            {"filterType": "LOT_SIZE", "stepSize": "0.00001000", "minQty": "0.00001000", "maxQty": "9000.00000000"},
            {"filterType": "MIN_NOTIONAL", "minNotional": "5.00000000", "applyToMarket": True},
            {"filterType": "MARKET_LOT_SIZE", "stepSize": "0.00000000", "minQty": "0.00000000", "maxQty": "0.00000000"},
            {"filterType": "ICEBERG_PARTS", "limit": 10},
        ],
    }
    row.update(overrides)
    return {"timezone": "UTC", "symbols": [row]}


def _service(payload=None, *, session_factory, clock=None):
    raw = json.dumps(payload or _payload(), separators=(",", ":")).encode()
    return BinanceSpotRuleCaptureService(
        session_factory=session_factory,
        fetcher=lambda symbol: raw,
        clock=clock or (lambda: datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)),
    ), raw


def test_capture_creates_unapproved_draft_with_exact_decimals_and_hash(isolated_database):
    service, raw = _service(session_factory=isolated_database.session_factory)
    result = service.capture_symbol("btcusdt")

    assert result.symbol == "BTCUSDT"
    assert result.rule.status == "DRAFT"
    assert result.rule.approved_at is None
    assert result.rule.provider == "BINANCE_SPOT"
    assert result.rule.base_asset == "BTC"
    assert result.rule.quote_currency == "USDT"
    assert result.rule.tick_size == Decimal("0.01000000")
    assert result.rule.min_price == Decimal("0.01000000")
    assert result.rule.max_price == Decimal("1000000.00000000")
    assert result.rule.step_size == Decimal("0.00001000")
    assert result.rule.min_quantity == Decimal("0.00001000")
    assert result.rule.max_quantity == Decimal("9000.00000000")
    assert result.rule.min_notional == Decimal("5.00000000")
    assert result.response_sha256 in result.rule.source_reference
    assert result.created is True


def test_capture_recovers_same_source_draft_after_concurrent_insert_wins(isolated_database):
    from app.services.paper_trading_rule_approval_service import PaperTradingRuleApprovalService

    symbol = f"RACE{uuid4().hex[:8].upper()}USDT"
    approval = PaperTradingRuleApprovalService(isolated_database.session_factory)

    class InsertThenLoseRace:
        def create_draft(self, **kwargs):
            approval.create_draft(**kwargs)
            # Simulate this worker losing the unique market/version insert race
            # after another transaction has persisted the identical source.
            raise RuntimeError("simulated concurrent unique constraint conflict")

        @staticmethod
        def _snapshot(rule):
            return approval._snapshot(rule)

    raw = json.dumps(_payload(symbol=symbol), separators=(",", ":")).encode()
    service = BinanceSpotRuleCaptureService(
        session_factory=isolated_database.session_factory,
        approval_service=InsertThenLoseRace(),
        fetcher=lambda requested: raw,
        clock=lambda: datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc),
    )

    result = service.capture_symbol(symbol)

    assert result.created is False
    assert result.rule.status == "DRAFT"
    assert result.rule.symbol == symbol
    with isolated_database.session_factory() as session:
        count = session.scalar(
            select(func.count()).select_from(PaperTradingRuleModel).where(
                PaperTradingRuleModel.symbol == symbol
            )
        )
    assert count == 1


def test_capture_is_idempotent_for_same_symbol_and_response(isolated_database):
    symbol = f"IDEM{uuid4().hex[:8].upper()}USDT"
    service, _ = _service(_payload(symbol=symbol), session_factory=isolated_database.session_factory)
    first = service.capture_symbol(symbol)
    second = service.capture_symbol(symbol)

    assert first.rule.id == second.rule.id
    assert first.rule.version == second.rule.version == 1
    assert first.created is True
    assert second.created is False
    with isolated_database.session_factory() as session:
        count = session.scalar(
            select(func.count()).select_from(PaperTradingRuleModel).where(
                PaperTradingRuleModel.symbol == symbol
            )
        )
    assert count == 1


@pytest.mark.parametrize(
    "filters",
    [
        [{"filterType": "PRICE_FILTER", "minPrice": "0.01", "maxPrice": "1000", "tickSize": "0.01"}],
        [
            {"filterType": "PRICE_FILTER", "tickSize": "0.01"},
            {"filterType": "PRICE_FILTER", "minPrice": "0.01", "maxPrice": "1000", "tickSize": "0.02"},
            {"filterType": "LOT_SIZE", "stepSize": "0.001", "minQty": "0.001", "maxQty": "10"},
            {"filterType": "MIN_NOTIONAL", "minNotional": "5"},
        ],
        [
            {"filterType": "PRICE_FILTER", "minPrice": "0.01", "maxPrice": "1000", "tickSize": "NaN"},
            {"filterType": "LOT_SIZE", "stepSize": "0.001", "minQty": "0.001", "maxQty": "10"},
            {"filterType": "MIN_NOTIONAL", "minNotional": "5"},
        ],
        [
            {"filterType": "PRICE_FILTER", "minPrice": "0.01", "maxPrice": "1000", "tickSize": "0.000000001"},
            {"filterType": "LOT_SIZE", "stepSize": "0.001", "minQty": "0.001", "maxQty": "10"},
            {"filterType": "MIN_NOTIONAL", "minNotional": "5"},
        ],
    ],
)
def test_capture_rejects_missing_duplicate_invalid_or_overprecision_filters(filters, isolated_database):
    payload = _payload(filters=filters)
    service, _ = _service(payload, session_factory=isolated_database.session_factory)
    with pytest.raises(BinanceRuleSourceError):
        service.capture_symbol("BTCUSDT")


def test_capture_rejects_unknown_or_unmodelled_price_or_position_filter(isolated_database):
    # These filters can constrain a plain Spot LIMIT BUY. Until the paper
    # validator models them, capture must fail closed rather than discard them.
    for filter_type in (
        "FUTURE_FILTER", "PERCENT_PRICE_BY_SIDE",
        "MAX_POSITION", "MAX_NUM_ORDERS",
    ):
        payload = _payload()
        payload["symbols"][0]["filters"].append({"filterType": filter_type})
        service, _ = _service(payload, session_factory=isolated_database.session_factory)
        with pytest.raises(BinanceRuleUnsupportedFilterError):
            service.capture_symbol("BTCUSDT")


def test_capture_rejects_notional_maximum_that_model_cannot_enforce(isolated_database):
    payload = _payload()
    payload["symbols"][0]["filters"] = [
        row for row in payload["symbols"][0]["filters"]
        if row["filterType"] != "MIN_NOTIONAL"
    ]
    payload["symbols"][0]["filters"].append({
        "filterType": "NOTIONAL", "minNotional": "5", "maxNotional": "100000",
    })
    service, _ = _service(payload, session_factory=isolated_database.session_factory)
    with pytest.raises(BinanceRuleUnsupportedFilterError):
        service.capture_symbol("BTCUSDT")


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "HALT"},
        {"quoteAsset": "BTC"},
        {"isSpotTradingAllowed": False},
        {"permissions": ["MARGIN"]},
    ],
)
def test_capture_rejects_non_trading_or_non_spot_symbols(overrides, isolated_database):
    service, _ = _service(_payload(**overrides), session_factory=isolated_database.session_factory)
    with pytest.raises(BinanceRuleSymbolUnavailableError):
        service.capture_symbol("BTCUSDT")


def test_capture_rejects_duplicate_symbol_rows_and_invalid_json(isolated_database):
    service, _ = _service({"symbols": [_payload()["symbols"][0], _payload()["symbols"][0]]}, session_factory=isolated_database.session_factory)
    with pytest.raises(BinanceRuleSymbolUnavailableError):
        service.capture_symbol("BTCUSDT")

    invalid = BinanceSpotRuleCaptureService(
        session_factory=isolated_database.session_factory,
        fetcher=lambda symbol: b"{not-json",
    )
    with pytest.raises(BinanceRuleSourceError):
        invalid.capture_symbol("BTCUSDT")


def test_capture_normalizes_naive_clock_to_utc(isolated_database):
    service, _ = _service(clock=lambda: datetime(2026, 12, 5, 12, 0), session_factory=isolated_database.session_factory)
    result = service.capture_symbol("BTCUSDT")
    assert result.captured_at.tzinfo is not None
    assert result.captured_at.utcoffset().total_seconds() == 0


def test_capture_does_not_call_exchange_when_fetcher_is_injected(isolated_database):
    calls = []
    raw = json.dumps(_payload()).encode()
    service = BinanceSpotRuleCaptureService(
        session_factory=isolated_database.session_factory,
        fetcher=lambda symbol: calls.append(symbol) or raw,
        clock=lambda: datetime.now(timezone.utc),
    )
    service.capture_symbol("BTCUSDT")
    assert calls == ["BTCUSDT"]



def test_capture_percent_price_persists_parameters_but_keeps_rule_pending(isolated_database):
    from app.services.paper_trading_rule_approval_service import (
        PaperTradingRuleApprovalService,
        TradingRuleStateError,
    )

    payload = _payload()
    payload["symbols"][0]["filters"].append({
        "filterType": "PERCENT_PRICE",
        "multiplierUp": "1.30000000",
        "multiplierDown": "0.70000000",
        "avgPriceMins": 5,
    })
    service, _ = _service(payload, session_factory=isolated_database.session_factory)
    result = service.capture_symbol("BTCUSDT")

    assert result.rule.percent_price_multiplier_up == Decimal("1.30000000")
    assert result.rule.percent_price_multiplier_down == Decimal("0.70000000")
    assert result.rule.percent_price_avg_price_mins == 5
    assert result.rule.validation_status == "PENDING"
    with pytest.raises(TradingRuleStateError, match="validación pendiente"):
        PaperTradingRuleApprovalService(isolated_database.session_factory).approve(
            result.rule.id, approved_by="test-operator",
            approval_reason="PERCENT_PRICE must remain blocked",
        )


@pytest.mark.parametrize(
    "percent_filter",
    [
        {"filterType": "PERCENT_PRICE", "multiplierUp": "1.2", "multiplierDown": "0.8"},
        {"filterType": "PERCENT_PRICE", "multiplierUp": "NaN", "multiplierDown": "0.8", "avgPriceMins": 5},
        {"filterType": "PERCENT_PRICE", "multiplierUp": "1.2", "multiplierDown": "0", "avgPriceMins": 5},
        {"filterType": "PERCENT_PRICE", "multiplierUp": "1.2", "multiplierDown": "0.8", "avgPriceMins": -1},
        {"filterType": "PERCENT_PRICE", "multiplierUp": "1.2", "multiplierDown": "0.8", "avgPriceMins": True},
    ],
)
def test_capture_rejects_malformed_percent_price_parameters(percent_filter, isolated_database):
    payload = _payload()
    payload["symbols"][0]["filters"].append(percent_filter)
    service, _ = _service(payload, session_factory=isolated_database.session_factory)
    with pytest.raises(BinanceRuleSourceError):
        service.capture_symbol("BTCUSDT")


def test_capture_percent_price_allows_zero_interval_but_keeps_rule_pending(isolated_database):
    payload = _payload()
    payload["symbols"][0]["filters"].append({
        "filterType": "PERCENT_PRICE",
        "multiplierUp": "1.2",
        "multiplierDown": "0.8",
        "avgPriceMins": 0,
    })
    service, _ = _service(payload, session_factory=isolated_database.session_factory)
    result = service.capture_symbol("BTCUSDT")
    assert result.rule.percent_price_avg_price_mins == 0
    assert result.rule.validation_status == "PENDING"


def test_capture_requires_explicit_session_factory():
    with pytest.raises(ValueError, match="fábrica de sesiones"):
        BinanceSpotRuleCaptureService(session_factory=None)



@pytest.mark.parametrize(
    "price_filter",
    [
        {"filterType": "PRICE_FILTER", "tickSize": "0.01", "minPrice": "0.01"},
        {"filterType": "PRICE_FILTER", "tickSize": "0.01", "minPrice": "NaN", "maxPrice": "100"},
        {"filterType": "PRICE_FILTER", "tickSize": "0.01", "minPrice": "0.01", "maxPrice": "0"},
        {"filterType": "PRICE_FILTER", "tickSize": "0.01", "minPrice": "10", "maxPrice": "1"},
        {"filterType": "PRICE_FILTER", "tickSize": "0.01", "minPrice": "-1", "maxPrice": "100"},
    ],
)
def test_capture_rejects_incomplete_or_invalid_price_filter_bounds(price_filter, isolated_database):
    payload = _payload()
    payload["symbols"][0]["filters"] = [
        price_filter if row["filterType"] == "PRICE_FILTER" else row
        for row in payload["symbols"][0]["filters"]
    ]
    service, _ = _service(payload, session_factory=isolated_database.session_factory)
    with pytest.raises(BinanceRuleSourceError):
        service.capture_symbol("BTCUSDT")


def test_capture_preserves_zero_as_disabled_price_bound(isolated_database):
    payload = _payload()
    payload["symbols"][0]["filters"][0]["minPrice"] = "0.00000000"
    service, _ = _service(payload, session_factory=isolated_database.session_factory)
    result = service.capture_symbol("BTCUSDT")
    assert result.rule.min_price == Decimal("0E-8")
    assert result.rule.max_price == Decimal("1000000.00000000")
