import json
import sqlite3

import pytest

from trading_engine.market_rules import (
    LocalMarketRulesError,
    PublicMarketRulesError,
    SQLiteMarketRulesStore,
    parse_binance_spot_market_rule,
)


def _payload(**symbol_changes):
    item = {
        "symbol": "BTCUSDT",
        "status": "TRADING",
        "baseAsset": "BTC",
        "quoteAsset": "USDT",
        "isSpotTradingAllowed": True,
        "filters": [
            {"filterType": "PRICE_FILTER", "minPrice": "0.01000000", "maxPrice": "0", "tickSize": "0.01000000"},
            {"filterType": "LOT_SIZE", "minQty": "0.00001000", "maxQty": "9000.00000000", "stepSize": "0.00001000"},
            {"filterType": "MIN_NOTIONAL", "minNotional": "5.00000000", "applyToMarket": True, "avgPriceMins": 5},
        ],
    }
    item.update(symbol_changes)
    return json.dumps({"symbols": [item]}).encode()


def test_parser_extracts_exact_spot_filters_and_keeps_rule_pending():
    rule = parse_binance_spot_market_rule(
        _payload(), "BTCUSDT", captured_at="2026-12-11T00:00:00Z"
    )
    assert rule["tick_size"] == "0.01"
    assert rule["min_price"] == "0.01"
    assert rule["max_price"] == "0"
    assert rule["step_size"] == "0.00001"
    assert rule["min_quantity"] == "0.00001"
    assert rule["max_quantity"] == "9000"
    assert rule["min_notional"] == "5"
    assert rule["status"] == "DRAFT"
    assert rule["validation_status"] == "PENDING"


def test_parser_preserves_percent_price_filter_as_pending():
    item = json.loads(_payload())["symbols"][0]
    item["filters"].append({
        "filterType": "PERCENT_PRICE", "multiplierUp": "5",
        "multiplierDown": "0.2", "avgPriceMins": 5,
    })
    rule = parse_binance_spot_market_rule(json.dumps({"symbols": [item]}).encode(), "BTCUSDT")
    assert rule["percent_price_multiplier_up"] == "5"
    assert rule["percent_price_multiplier_down"] == "0.2"
    assert rule["percent_price_avg_price_mins"] == 5
    assert rule["validation_status"] == "PENDING"


@pytest.mark.parametrize("changes", [
    {"status": "BREAK"},
    {"isSpotTradingAllowed": False},
    {"quoteAsset": "BUSD"},
    {"filters": []},
    {"filters": [
        {"filterType": "PRICE_FILTER", "minPrice": "0", "maxPrice": "0", "tickSize": "0.01"},
        {"filterType": "PRICE_FILTER", "minPrice": "0", "maxPrice": "0", "tickSize": "0.01"},
    ]},
])
def test_parser_rejects_nontrading_or_ambiguous_exchange_info(changes):
    with pytest.raises(PublicMarketRulesError):
        parse_binance_spot_market_rule(_payload(**changes), "BTCUSDT")


def test_parser_rejects_missing_required_filter():
    item = json.loads(_payload())["symbols"][0]
    item["filters"] = [f for f in item["filters"] if f["filterType"] != "LOT_SIZE"]
    with pytest.raises(PublicMarketRulesError, match="Faltan"):
        parse_binance_spot_market_rule(json.dumps({"symbols": [item]}).encode(), "BTCUSDT")


def test_store_persists_immutable_pending_version_and_reopens(tmp_path):
    path = tmp_path / "paper.sqlite3"
    rule = parse_binance_spot_market_rule(_payload(), "BTCUSDT", captured_at="2026-12-11T00:00:00Z")
    saved = SQLiteMarketRulesStore(path).save(rule)
    reopened = SQLiteMarketRulesStore(path).latest("BTCUSDT")
    assert saved["version"] == 1
    assert saved["status"] == "DRAFT"
    assert saved["validation_status"] == "PENDING"
    assert reopened["tick_size"] == "0.01"
    assert reopened["approved_at"] is None
    assert reopened["approved_by"] is None


def test_store_does_not_duplicate_identical_capture_and_versions_new_capture(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLiteMarketRulesStore(path)
    first = parse_binance_spot_market_rule(_payload(), "BTCUSDT", captured_at="2026-12-11T00:00:00Z")
    same = store.save(first)
    repeated = store.save(first)
    later = parse_binance_spot_market_rule(_payload(), "BTCUSDT", captured_at="2026-12-11T00:01:00Z")
    next_version = store.save(later)
    assert same["rule_id"] == repeated["rule_id"]
    assert next_version["version"] == 2
    assert store.latest("BTCUSDT")["status"] == "DRAFT"


def test_store_rejects_attempt_to_save_approved_or_incomplete_rule(tmp_path):
    store = SQLiteMarketRulesStore(tmp_path / "paper.sqlite3")
    rule = parse_binance_spot_market_rule(_payload(), "BTCUSDT")
    approved = dict(rule, status="APPROVED", validation_status="VALIDATED")
    with pytest.raises(LocalMarketRulesError):
        store.save(approved)
    incomplete = dict(rule, percent_price_multiplier_up="2")
    with pytest.raises(LocalMarketRulesError):
        store.save(incomplete)
