import json
import sqlite3
from datetime import datetime, timezone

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



def test_rule_validation_requires_fresh_latest_snapshot_and_approval_is_audited(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLiteMarketRulesStore(path)
    captured = "2026-12-11T00:00:00Z"
    rule = store.save(parse_binance_spot_market_rule(_payload(), "BTCUSDT", captured_at=captured))
    now = datetime(2026, 12, 11, 0, 10, tzinfo=timezone.utc)

    validated = store.validate(rule["rule_id"], now=now)
    assert validated["validation_status"] == "VALIDATED"
    assert validated["status"] == "DRAFT"

    approved = store.approve(
        rule["rule_id"], approved_by="Operador local",
        approval_reason="Filtros públicos comprobados; comisión y margen se revisan por separado.",
        now=now,
    )
    assert approved["status"] == "APPROVED"
    assert approved["validation_status"] == "VALIDATED"
    assert approved["approved_by"] == "Operador local"
    assert approved["approved_at"] is not None
    assert store.approve(
        rule["rule_id"], approved_by="Operador local",
        approval_reason="Filtros públicos comprobados; comisión y margen se revisan por separado.",
        now=now,
    )["rule_id"] == rule["rule_id"]


def test_rule_validation_rejects_stale_snapshot_and_old_version(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLiteMarketRulesStore(path)
    first = store.save(parse_binance_spot_market_rule(
        _payload(), "BTCUSDT", captured_at="2026-12-10T00:00:00Z"
    ))
    now = datetime(2026, 12, 11, 0, 10, tzinfo=timezone.utc)
    with pytest.raises(LocalMarketRulesError, match="15 minutos"):
        store.validate(first["rule_id"], now=now)

    second = store.save(parse_binance_spot_market_rule(
        _payload(), "BTCUSDT", captured_at="2026-12-11T00:05:00Z"
    ))
    with pytest.raises(LocalMarketRulesError, match="más reciente"):
        store.validate(first["rule_id"], now=now)
    assert store.validate(second["rule_id"], now=now)["validation_status"] == "VALIDATED"


def test_older_approved_rule_is_not_active_after_newer_capture(tmp_path):
    store = SQLiteMarketRulesStore(tmp_path / "paper.sqlite3")
    now = datetime(2026, 12, 11, 0, 10, tzinfo=timezone.utc)
    first = store.save(parse_binance_spot_market_rule(
        _payload(), "BTCUSDT", captured_at="2026-12-11T00:00:00Z"
    ))
    store.validate(first["rule_id"], now=now)
    store.approve(first["rule_id"], approved_by="Local user", approval_reason="Initial review.", now=now)
    newer = store.save(parse_binance_spot_market_rule(
        _payload(), "BTCUSDT", captured_at="2026-12-11T00:09:00Z"
    ))
    assert newer["version"] > first["version"]
    assert store.approved("BTCUSDT") is None
    with pytest.raises(LocalMarketRulesError, match="más reciente"):
        store.validate(first["rule_id"], now=now)


def test_rule_cannot_be_approved_without_validation_or_changed_after_approval(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLiteMarketRulesStore(path)
    rule = store.save(parse_binance_spot_market_rule(
        _payload(), "BTCUSDT", captured_at="2026-12-11T00:00:00Z"
    ))
    now = datetime(2026, 12, 11, 0, 5, tzinfo=timezone.utc)
    with pytest.raises(LocalMarketRulesError, match="validada"):
        store.approve(rule["rule_id"], approved_by="Operador", approval_reason="Motivo", now=now)
    validated = store.validate(rule["rule_id"], now=now)
    approved = store.approve(
        validated["rule_id"], approved_by="Operador",
        approval_reason="Verificación de filtros", now=now,
    )
    connection = sqlite3.connect(path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE paper_local_market_rules SET approval_reason='cambiado' WHERE rule_id=?",
                (rule["rule_id"],),
            )
    finally:
        connection.close()
    assert approved["status"] == "APPROVED"
