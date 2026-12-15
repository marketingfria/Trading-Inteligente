from decimal import Decimal
import json

import pytest

from trading_engine.android_app import create_paper_wallet, dashboard_snapshot, prepare_local_database


def test_dashboard_does_not_invent_wallet_balance(tmp_path):
    result = json.loads(dashboard_snapshot(str(tmp_path)))
    assert not (tmp_path / "trading-inteligente" / "paper-wallet.sqlite3").exists()
    assert result["mode"] == "PAPER"
    assert result["engine_status"] == "STOPPED"
    assert result["live_trading_enabled"] is False


    assert result["connected"] is False
    assert result["wallet"]["status"] == "NOT_INITIALIZED"
    assert result["wallet"]["balance"] is None
    assert result["market_data_status"] == "NOT_CONNECTED"
    assert result["session_vwap"]["status"] == "NOT_AVAILABLE"
    assert result["session_vwap"]["freshness_status"] == "MISSING"
    assert result["session_vwap"]["value"] is None
    assert result["analysis_status"] == "BLOCKED"
    assert result["analysis"]["recommendation"] is None
    assert result["analysis"]["execution_authorized"] is False
    assert result["risk_policy"]["latest"] is None
    assert result["risk_policy"]["approved"] is None
    assert result["risk_policy"]["execution_authorized"] is False
    assert result["multitimeframe_analysis"]["status"] == "INCOMPLETE"
    assert result["multitimeframe_analysis"]["missing_intervals"] == ["1m", "5m", "15m", "1h", "4h"]


def test_user_can_create_and_reopen_local_paper_wallet(tmp_path):
    created = json.loads(create_paper_wallet(str(tmp_path), "250.50"))
    reopened = json.loads(dashboard_snapshot(str(tmp_path)))
    assert created["status"] == "READY"
    assert created["balance"] == "250.5"
    assert reopened["wallet"]["status"] == "READY"
    assert reopened["wallet"]["balance"] == "250.5"
    assert reopened["wallet"]["ledger_entries"] == 1


def test_paper_wallet_rejects_invalid_amounts(tmp_path):
    with pytest.raises(ValueError):
        create_paper_wallet(str(tmp_path), "1,50")
    with pytest.raises(ValueError):
        create_paper_wallet(str(tmp_path), "0")


def test_dashboard_reads_persisted_market_quote_and_health(tmp_path):
    from trading_engine.market_data_store import SQLiteMarketDataStore
    from datetime import datetime, timezone

    store = SQLiteMarketDataStore(tmp_path / "trading-inteligente" / "paper-wallet.sqlite3")
    now = datetime.now(timezone.utc).isoformat()
    store.save_quote({
        "status": "FRESH",
        "provider": "BINANCE_SPOT",
        "symbol": "BTCUSDT",
        "bid": "10.1",
        "ask": "10.2",
        "last": "10.15",
        "source_event_at": now,
        "received_at": now,
        "age_ms": 0,
    })

    result = json.loads(dashboard_snapshot(str(tmp_path)))
    assert result["market_data_status"] == "FRESH"
    assert result["market_data"]["latest_quote"]["last"] == "10.15"
    assert result["analysis_status"] == "DATA_READY"
    assert result["analysis"]["can_evaluate_strategy"] is False
    assert result["analysis"]["recommendation"] is None


def test_android_market_fetch_persists_quote_and_records_failure(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    import trading_engine.android_app as android_app

    now = datetime.now(timezone.utc).isoformat()
    quote = {
        "status": "FRESH",
        "provider": "BINANCE_SPOT",
        "symbol": "BTCUSDT",
        "bid": "10.1",
        "ask": "10.2",
        "last": "10.15",
        "source_event_at": now,
        "received_at": now,
        "age_ms": 0,
    }
    monkeypatch.setattr(android_app, "fetch_public_ticker_json", lambda symbol: json.dumps(quote))
    success = json.loads(android_app.fetch_and_store_market_ticker(str(tmp_path)))
    assert success["status"] == "FRESH"
    assert success["persistence_status"] == "SAVED"
    assert success["latest_quote"]["last"] == "10.15"

    monkeypatch.setattr(
        android_app, "fetch_public_ticker_json",
        lambda symbol: (_ for _ in ()).throw(TimeoutError("network detail")),
    )
    failed = json.loads(android_app.fetch_and_store_market_ticker(str(tmp_path)))
    assert failed["status"] == "ERROR"
    assert failed["latest_quote"]["last"] == "10.15"
    assert failed["feed_health"]["status"] == "ERROR"
    assert "network detail" not in json.dumps(failed)

    blocked_dashboard = json.loads(android_app.dashboard_snapshot(str(tmp_path)))
    assert blocked_dashboard["market_data_status"] == "ERROR"
    assert blocked_dashboard["market_data"]["feed_health"]["status"] == "ERROR"
    assert blocked_dashboard["market_data"]["latest_quote"]["last"] == "10.15"

    newer = dict(quote)
    newer["source_event_at"] = (datetime.fromisoformat(now) + timedelta(seconds=1)).isoformat()
    newer["received_at"] = newer["source_event_at"]
    newer["last"] = "10.25"
    monkeypatch.setattr(android_app, "fetch_public_ticker_json", lambda symbol: json.dumps(newer))
    recovered = json.loads(android_app.fetch_and_store_market_ticker(str(tmp_path)))
    assert recovered["status"] == "FRESH"
    recovered_dashboard = json.loads(android_app.dashboard_snapshot(str(tmp_path)))
    assert recovered_dashboard["market_data_status"] == "FRESH"
    assert recovered_dashboard["market_data"]["feed_health"]["status"] == "FRESH"
    assert recovered_dashboard["market_data"]["latest_quote"]["last"] == "10.25"


def test_android_facade_persists_coordinated_multitimeframe_batch(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    import trading_engine.android_app as android_app

    captured_at = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    datasets = tuple(
        SimpleNamespace(manifest=SimpleNamespace(captured_at=captured_at), interval=interval)
        for interval in ("1m", "5m", "15m", "1h", "4h")
    )
    calculated = []
    saved_calls = []
    monkeypatch.setattr(
        android_app, "fetch_public_ohlcv_multi_interval",
        lambda **kwargs: datasets,
    )
    def calculate(dataset):
        result = {"symbol": "BTCUSDT", "interval": dataset.interval}
        calculated.append(result)
        return result
    monkeypatch.setattr(android_app, "calculate_technical_indicators", calculate)
    def save_batch(self, snapshots, *, capture_id, captured_at, task_id=None, connection=None):
        saved_calls.append((snapshots, capture_id, captured_at))
        return tuple({
            **item, "capture_id": capture_id, "captured_at": captured_at,
            "task_id": task_id,
        } for item in snapshots)
    monkeypatch.setattr(android_app.SQLiteTechnicalAnalysisStore, "save_batch", save_batch)

    response = json.loads(android_app.fetch_and_analyze_market_history_multi_interval(str(tmp_path)))

    assert response["status"] == "READY"
    assert [item["interval"] for item in response["intervals"]] == ["1m", "5m", "15m", "1h", "4h"]
    assert response["execution_authorized"] is False
    assert len(saved_calls) == 1
    assert [item["interval"] for item in saved_calls[0][0]] == ["1m", "5m", "15m", "1h", "4h"]
    assert saved_calls[0][2] == "2026-12-12T12:00:00.000000Z"


def test_android_facade_does_not_save_partial_multitimeframe_batch(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    import trading_engine.android_app as android_app

    captured_at = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    datasets = tuple(
        SimpleNamespace(manifest=SimpleNamespace(captured_at=captured_at), interval=interval)
        for interval in ("1m", "5m", "15m", "1h", "4h")
    )
    saved = []
    monkeypatch.setattr(android_app, "fetch_public_ohlcv_multi_interval", lambda **kwargs: datasets)
    def calculate(dataset):
        if dataset.interval == "5m":
            raise ValueError("calculation failed")
        return {"symbol": "BTCUSDT", "interval": dataset.interval}
    monkeypatch.setattr(android_app, "calculate_technical_indicators", calculate)
    monkeypatch.setattr(
        android_app.SQLiteTechnicalAnalysisStore, "save_batch",
        lambda *args, **kwargs: saved.append(True),
    )

    response = json.loads(android_app.fetch_and_analyze_market_history_multi_interval(str(tmp_path)))

    assert response["status"] == "ERROR"
    assert response["batch"]["status"] == "INCOMPLETE"
    assert saved == []
    assert response["execution_authorized"] is False


def test_android_facade_fetches_calculates_and_persists_technical_analysis(tmp_path, monkeypatch):
    import trading_engine.android_app as android_app

    calculated = {
        "status": "READY",
        "symbol": "BTCUSDT",
        "interval": "1m",
        "bar_count": 100,
        "last_closed_at": "2026-01-01T00:01:00+00:00",
        "last_close": "65000.125",
        "indicators": {
            "rsi_14": "55.25",
            "ema_12": "64990.1",
            "ema_26": "64980.2",
            "macd_12_26": "9.9",
            "macd_signal_9": "8.8",
            "macd_histogram": "1.1",
        },
        "recommendation": None,
        "strategy_evaluation_enabled": False,
        "execution_authorized": False,
    }
    monkeypatch.setattr(android_app, "fetch_public_ohlcv", lambda **kwargs: object())
    monkeypatch.setattr(android_app, "calculate_technical_indicators", lambda dataset: calculated)

    response = json.loads(android_app.fetch_and_analyze_market_history(str(tmp_path)))
    dashboard = json.loads(android_app.dashboard_snapshot(str(tmp_path)))

    assert response["status"] == "READY"
    assert response["task_status"] == "COMPLETED"
    assert response["analysis"]["indicators"]["rsi_14"] == "55.25"
    assert dashboard["technical_analysis"]["last_close"] == "65000.125"
    assert dashboard["technical_analysis"]["execution_authorized"] is False
    assert dashboard["technical_analysis"]["recommendation"] is None


def test_failed_market_history_refresh_preserves_last_valid_analysis(tmp_path, monkeypatch):
    import trading_engine.android_app as android_app

    calculated = {
        "status": "READY", "symbol": "BTCUSDT", "interval": "1m", "bar_count": 100,
        "last_closed_at": "2026-01-01T00:01:00+00:00", "last_close": "65000",
        "indicators": {
            "rsi_14": "50", "ema_12": "64990", "ema_26": "64980",
            "macd_12_26": "10", "macd_signal_9": "9", "macd_histogram": "1",
        },
        "recommendation": None, "strategy_evaluation_enabled": False,
        "execution_authorized": False,
    }
    monkeypatch.setattr(android_app, "fetch_public_ohlcv", lambda **kwargs: object())
    monkeypatch.setattr(android_app, "calculate_technical_indicators", lambda dataset: calculated)
    android_app.fetch_and_analyze_market_history(str(tmp_path))

    monkeypatch.setattr(
        android_app, "fetch_public_ohlcv",
        lambda **kwargs: (_ for _ in ()).throw(TimeoutError("private network detail")),
    )
    failed = json.loads(android_app.fetch_and_analyze_market_history(str(tmp_path)))
    assert failed["status"] == "ERROR"
    assert failed["task_status"] == "FAILED"
    assert failed["analysis"]["last_close"] == "65000"
    assert "private network detail" not in json.dumps(failed)


def test_android_facade_creates_lists_and_cancels_local_paper_orders(tmp_path):
    import trading_engine.android_app as android_app

    android_app.create_paper_wallet(str(tmp_path), "1000")
    created = json.loads(android_app.create_paper_order(
        str(tmp_path), "BTCUSDT", "LIMIT", "0.001", "60000",
        "android-paper-order-create-001", "65000",
    ))
    assert created["status"] == "AWAITING_PRICE"
    assert created["execution_authorized"] is False
    listed = json.loads(android_app.list_paper_orders(str(tmp_path)))
    assert len(listed) == 1
    assert listed[0]["order_id"] == created["order_id"]

    cancelled = json.loads(android_app.cancel_paper_order(
        str(tmp_path), created["order_id"], "android-paper-order-cancel-001"
    ))
    assert cancelled["status"] == "CANCELLED"
    assert cancelled["version"] == 2

    dashboard = json.loads(android_app.dashboard_snapshot(str(tmp_path)))
    assert dashboard["paper_orders"][0]["status"] == "CANCELLED"
    assert dashboard["paper_orders"][0]["execution_authorized"] is False


def test_android_facade_rejects_order_before_wallet_exists(tmp_path):
    import trading_engine.android_app as android_app

    with pytest.raises(Exception, match="cartera virtual PAPER"):
        android_app.create_paper_order(
            str(tmp_path), "BTCUSDT", "LIMIT", "0.001", "60000",
            "android-paper-order-no-wallet", "65000",
        )


def test_android_facade_captures_public_market_rules_as_pending(tmp_path, monkeypatch):
    import trading_engine.android_app as android_app
    from trading_engine.market_rules import parse_binance_spot_market_rule
    import json as json_module

    payload = {
        "symbols": [{
            "symbol": "BTCUSDT", "status": "TRADING", "baseAsset": "BTC",
            "quoteAsset": "USDT", "isSpotTradingAllowed": True,
            "filters": [
                {"filterType": "PRICE_FILTER", "minPrice": "0.01", "maxPrice": "0", "tickSize": "0.01"},
                {"filterType": "LOT_SIZE", "minQty": "0.00001", "maxQty": "9000", "stepSize": "0.00001"},
                {"filterType": "MIN_NOTIONAL", "minNotional": "5"},
            ],
        }]
    }
    monkeypatch.setattr(
        android_app, "fetch_public_spot_market_rule",
        lambda symbol: parse_binance_spot_market_rule(
            json_module.dumps(payload).encode(), symbol,
            captured_at="2026-12-11T00:00:00Z",
        ),
    )
    response = json.loads(android_app.fetch_and_store_public_market_rules(str(tmp_path)))
    dashboard = json.loads(android_app.dashboard_snapshot(str(tmp_path)))
    assert response["status"] == "SAVED"
    assert response["rule"]["status"] == "DRAFT"
    assert response["rule"]["validation_status"] == "PENDING"
    assert response["execution_authorized"] is False
    assert dashboard["market_rules"]["symbol"] == "BTCUSDT"
    assert dashboard["market_rules"]["approved_at"] is None


def test_android_facade_creates_cost_policy_draft_without_approval(tmp_path):
    import trading_engine.android_app as android_app

    response = json.loads(android_app.create_paper_cost_policy_draft(
        str(tmp_path), "BTCUSDT", "0.001", "0.0025"
    ))
    dashboard = json.loads(android_app.dashboard_snapshot(str(tmp_path)))

    assert response["status"] == "DRAFT"
    assert response["policy"]["fee_rate"] == "0.001"
    assert response["policy"]["slippage_buffer_rate"] == "0.0025"
    assert response["policy"]["approved_at"] is None
    assert response["policy"]["approved_by"] is None
    assert response["execution_authorized"] is False
    assert dashboard["cost_policy"]["policy_id"] == response["policy"]["policy_id"]

def test_android_facade_approves_cost_policy_only_with_explicit_audit_fields(tmp_path):
    import trading_engine.android_app as android_app
    draft_response = json.loads(android_app.create_paper_cost_policy_draft(
        str(tmp_path), "BTCUSDT", "0.001", "0.002"
    ))
    policy_id = draft_response["policy"]["policy_id"]
    rejected = json.loads(android_app.approve_paper_cost_policy(
        str(tmp_path), policy_id, "", ""
    ))
    assert rejected["status"] == "ERROR"
    assert rejected["execution_authorized"] is False

    approved = json.loads(android_app.approve_paper_cost_policy(
        str(tmp_path), policy_id, "Local user", "Verified current fee tier and selected simulation buffer."
    ))
    assert approved["status"] == "APPROVED"
    assert approved["policy"]["approved_by"] == "Local user"
    assert approved["policy"]["approval_reason"] == "Verified current fee tier and selected simulation buffer."
    assert approved["execution_authorized"] is False
    dashboard = json.loads(android_app.dashboard_snapshot(str(tmp_path)))
    assert dashboard["cost_policy"]["status"] == "APPROVED"
    assert dashboard["cost_policy"]["policy_id"] == policy_id

def test_android_facade_validates_and_audits_market_rule_approval(tmp_path, monkeypatch):
    import json as json_module
    from datetime import datetime, timezone
    import trading_engine.android_app as android_app
    from trading_engine.market_rules import parse_binance_spot_market_rule

    payload = {
        "symbols": [{
            "symbol": "BTCUSDT", "status": "TRADING", "baseAsset": "BTC",
            "quoteAsset": "USDT", "isSpotTradingAllowed": True,
            "filters": [
                {"filterType": "PRICE_FILTER", "minPrice": "0.01", "maxPrice": "0", "tickSize": "0.01"},
                {"filterType": "LOT_SIZE", "minQty": "0.00001", "maxQty": "9000", "stepSize": "0.00001"},
                {"filterType": "MIN_NOTIONAL", "minNotional": "5"},
            ],
        }]
    }
    captured_at = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(
        android_app, "fetch_public_spot_market_rule",
        lambda symbol: parse_binance_spot_market_rule(
            json_module.dumps(payload).encode(), symbol, captured_at=captured_at
        ),
    )

    captured = json.loads(android_app.fetch_and_store_public_market_rules(str(tmp_path)))
    rule_id = captured["rule"]["rule_id"]
    assert captured["rule"]["validation_status"] == "PENDING"

    validated = json.loads(android_app.validate_paper_market_rules(str(tmp_path), rule_id))
    assert validated["status"] == "VALIDATED"
    assert validated["rule"]["validation_status"] == "VALIDATED"
    assert validated["rule"]["status"] == "DRAFT"
    assert validated["execution_authorized"] is False

    rejected = json.loads(android_app.approve_paper_market_rules(str(tmp_path), rule_id, "", ""))
    assert rejected["status"] == "ERROR"
    assert rejected["execution_authorized"] is False

    approved = json.loads(android_app.approve_paper_market_rules(
        str(tmp_path), rule_id, "Local user",
        "Reviewed the current BTCUSDT Spot filters for PAPER simulation."
    ))
    assert approved["status"] == "APPROVED"
    assert approved["rule"]["approved_by"] == "Local user"
    assert approved["rule"]["approval_reason"] == (
        "Reviewed the current BTCUSDT Spot filters for PAPER simulation."
    )
    assert approved["execution_authorized"] is False
    dashboard = json.loads(android_app.dashboard_snapshot(str(tmp_path)))
    assert dashboard["market_rules"]["rule_id"] == rule_id
    assert dashboard["market_rules"]["status"] == "APPROVED"




def test_dashboard_exposes_latest_and_approved_risk_policy_read_only(tmp_path):
    from trading_engine.local_risk_policy import SQLiteRiskPolicyStore

    database = tmp_path / "trading-inteligente" / "paper-wallet.sqlite3"
    store = SQLiteRiskPolicyStore(database)
    draft = store.create_draft(
        max_risk_per_trade_percent="0.5",
        max_open_exposure_percent="10",
        max_daily_loss_percent="2",
        max_open_orders=3,
        max_quote_age_seconds=15,
        max_spread_bps="25",
        allowed_symbols=["BTCUSDT"],
        allowed_order_types=["LIMIT"],
    )

    pending = json.loads(dashboard_snapshot(str(tmp_path)))
    assert pending["risk_policy"]["latest"]["policy_id"] == draft["policy_id"]
    assert pending["risk_policy"]["latest"]["status"] == "DRAFT"
    assert pending["risk_policy"]["latest"]["validation_status"] == "PENDING"
    assert pending["risk_policy"]["approved"] is None
    assert pending["risk_policy"]["execution_authorized"] is False

    store.validate(draft["policy_id"])
    store.approve(
        draft["policy_id"],
        approved_by="Local user",
        approval_reason="Explicit PAPER policy review.",
    )
    approved = json.loads(dashboard_snapshot(str(tmp_path)))
    assert approved["risk_policy"]["latest"]["status"] == "APPROVED"
    assert approved["risk_policy"]["approved"]["policy_id"] == draft["policy_id"]
    assert approved["risk_policy"]["execution_authorized"] is False
    assert approved["engine_status"] == "STOPPED"
    assert approved["live_trading_enabled"] is False



def test_dashboard_uses_coherent_snapshot_and_preserves_all_symbol_orders(tmp_path):
    from trading_engine.domain_contracts import CreatePaperOrder
    from trading_engine.local_order_store import SQLitePaperOrderStore

    database = tmp_path / "trading-inteligente" / "paper-wallet.sqlite3"
    create_paper_wallet(str(tmp_path), "250")
    SQLitePaperOrderStore(database).create(CreatePaperOrder(
        symbol="ETHUSDT",
        side="LONG",
        trade_action="BUY",
        order_type="LIMIT",
        quantity=Decimal("0.01"),
        stop_price=Decimal("2000"),
        limit_price=Decimal("2100"),
        idempotency_key="dashboard-eth-order-001",
    ))

    result = json.loads(dashboard_snapshot(str(tmp_path)))

    assert result["wallet"]["balance"] == "250"
    assert len(result["paper_orders"]) == 1
    assert result["paper_orders"][0]["symbol"] == "ETHUSDT"
    assert result["paper_orders"][0]["status"] == "AWAITING_PRICE"
    assert result["paper_orders"][0]["decision"] == "READ"
    assert result["paper_orders"][0]["execution_authorized"] is False
    assert result["risk_policy"]["execution_authorized"] is False



def test_dashboard_evaluates_each_order_against_its_own_symbol_and_stays_blocked(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    import json as json_module
    from trading_engine.domain_contracts import CreatePaperOrder
    from trading_engine.local_order_store import SQLitePaperOrderStore
    from trading_engine.market_data_store import SQLiteMarketDataStore
    from trading_engine.local_cost_policy import SQLiteCostPolicyStore
    from trading_engine.market_rules import SQLiteMarketRulesStore, parse_binance_spot_market_rule
    from trading_engine.local_risk_policy import SQLiteRiskPolicyStore

    database = tmp_path / "trading-inteligente" / "paper-wallet.sqlite3"
    create_paper_wallet(str(tmp_path), "500")
    orders = SQLitePaperOrderStore(database)
    for symbol, suffix in (("BTCUSDT", "btc"), ("ETHUSDT", "eth")):
        orders.create(CreatePaperOrder(
            symbol=symbol, side="LONG", trade_action="BUY", order_type="LIMIT",
            quantity=Decimal("0.01"), stop_price=Decimal("10"),
            limit_price=Decimal("11"), idempotency_key=f"evaluation-{suffix}-order",
        ))

    now = datetime.now(timezone.utc)
    timestamp = now.isoformat()
    SQLiteMarketDataStore(database).save_quote({
        "status": "FRESH", "provider": "BINANCE_SPOT", "symbol": "BTCUSDT",
        "bid": "10.1", "ask": "10.2", "last": "10.15",
        "source_event_at": timestamp, "received_at": timestamp, "age_ms": 0,
    })

    risk = SQLiteRiskPolicyStore(database)
    risk_draft = risk.create_draft(
        max_risk_per_trade_percent="0.5", max_open_exposure_percent="10",
        max_daily_loss_percent="2", max_open_orders=3, max_quote_age_seconds=15,
        max_spread_bps="25", allowed_symbols=["BTCUSDT"],
        allowed_order_types=["LIMIT"],
    )
    risk.validate(risk_draft["policy_id"])
    risk.approve(
        risk_draft["policy_id"], approved_by="Local user",
        approval_reason="Explicit PAPER test approval.",
    )

    costs = SQLiteCostPolicyStore(database)
    cost_draft = costs.create_draft("BTCUSDT", "0.001", "0.002")
    costs.approve(
        cost_draft["policy_id"], approved_by="Local user",
        approval_reason="Explicit BTC cost test approval.",
    )

    payload = {"symbols": [{
        "symbol": "BTCUSDT", "status": "TRADING", "baseAsset": "BTC",
        "quoteAsset": "USDT", "isSpotTradingAllowed": True,
        "filters": [
            {"filterType": "PRICE_FILTER", "minPrice": "0.01", "maxPrice": "0", "tickSize": "0.01"},
            {"filterType": "LOT_SIZE", "minQty": "0.00001", "maxQty": "9000", "stepSize": "0.00001"},
            {"filterType": "MIN_NOTIONAL", "minNotional": "5"},
        ],
    }]}
    rule = parse_binance_spot_market_rule(
        json_module.dumps(payload).encode(), "BTCUSDT", captured_at=timestamp
    )
    rules = SQLiteMarketRulesStore(database)
    saved_rule = rules.save(rule)
    rules.validate(saved_rule["rule_id"], now=now)
    rules.approve(
        saved_rule["rule_id"], approved_by="Local user",
        approval_reason="Explicit BTC rules test approval.", now=now,
    )

    result = json.loads(dashboard_snapshot(str(tmp_path)))
    evaluations = {item["symbol"]: item for item in result["paper_evaluations"]}

    assert evaluations["BTCUSDT"]["status"] == "BLOCKED_ACCOUNTING"
    assert evaluations["BTCUSDT"]["blockers"] == ["BLOCKED_ACCOUNTING"]
    assert evaluations["BTCUSDT"]["evidence"]["feed_ready"] is True
    assert evaluations["BTCUSDT"]["evidence"]["quote_fresh"] is True
    assert evaluations["BTCUSDT"]["evidence"]["cost_policy_approved"] is True
    assert evaluations["BTCUSDT"]["evidence"]["market_rules_approved"] is True

    assert evaluations["ETHUSDT"]["status"] == "WAITING_FOR_FEED"
    assert evaluations["ETHUSDT"]["blockers"] == [
        "WAITING_FOR_FEED", "WAITING_FOR_PRICE", "BLOCKED_RISK_POLICY",
        "BLOCKED_COST_POLICY", "BLOCKED_MARKET_RULES", "BLOCKED_ACCOUNTING",
    ]
    assert evaluations["ETHUSDT"]["evidence"]["feed_ready"] is False
    assert evaluations["ETHUSDT"]["evidence"]["quote_fresh"] is False
    assert evaluations["ETHUSDT"]["evidence"]["risk_policy_approved"] is False
    assert evaluations["ETHUSDT"]["evidence"]["cost_policy_approved"] is False
    assert evaluations["ETHUSDT"]["evidence"]["market_rules_approved"] is False

    for item in result["paper_evaluations"]:
        assert item["informational_only"] is True
        assert item["execution_authorized"] is False
        assert item["reservation_created"] is False
        assert item["fill_created"] is False
        assert item["order_mutated"] is False
    assert result["engine_status"] == "STOPPED"
    assert result["live_trading_enabled"] is False

    # A newer DRAFT must invalidate reliance on each older APPROVED version.
    newer_risk = risk.create_draft(
        max_risk_per_trade_percent="0.4", max_open_exposure_percent="9",
        max_daily_loss_percent="2", max_open_orders=3, max_quote_age_seconds=10,
        max_spread_bps="20", allowed_symbols=["BTCUSDT"],
        allowed_order_types=["LIMIT"],
    )
    newer_cost = costs.create_draft("BTCUSDT", "0.0015", "0.0025")
    newer_rule_payload = json_module.loads(json_module.dumps(payload))
    newer_rule_payload["symbols"][0]["filters"][0]["tickSize"] = "0.02"
    newer_rule = parse_binance_spot_market_rule(
        json_module.dumps(newer_rule_payload).encode(), "BTCUSDT", captured_at=timestamp
    )
    rules.save(newer_rule)

    pending_result = json.loads(dashboard_snapshot(str(tmp_path)))
    pending_btc = next(
        item for item in pending_result["paper_evaluations"]
        if item["symbol"] == "BTCUSDT"
    )
    assert pending_btc["evidence"]["risk_policy_approved"] is False
    assert pending_btc["evidence"]["cost_policy_approved"] is False
    assert pending_btc["evidence"]["market_rules_approved"] is False
    assert pending_btc["execution_authorized"] is False
    assert pending_btc["reservation_created"] is False
    assert pending_btc["fill_created"] is False
    assert pending_btc["order_mutated"] is False



def test_startup_prepares_existing_v8_database_before_read_only_dashboard(tmp_path):
    import sqlite3
    from trading_engine.android_database import MIGRATIONS, migrate_database

    database = tmp_path / "trading-inteligente" / "paper-wallet.sqlite3"
    database.parent.mkdir(parents=True)
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    try:
        assert migrate_database(connection, migrations=MIGRATIONS[:-9]) == 8
    finally:
        connection.close()

    assert prepare_local_database(str(tmp_path)) is True
    with sqlite3.connect(database) as upgraded:
        assert upgraded.execute("PRAGMA user_version").fetchone()[0] == 17
        columns = {
            row[1] for row in upgraded.execute("PRAGMA table_info(market_analysis_latest)")
        }
        assert {"ema_50", "ema_200", "atr_14", "di_plus_14", "di_minus_14", "dx_14", "adx_14", "bollinger_middle_20", "bollinger_upper_20_2", "bollinger_lower_20_2", "volume_base_last", "volume_base_sma20_previous", "relative_volume20", "volume_status", "range_high20", "range_low20", "range_position", "capture_id", "captured_at"} <= columns


def test_startup_does_not_create_a_missing_local_database(tmp_path):
    assert prepare_local_database(str(tmp_path)) is False
    assert not (tmp_path / "trading-inteligente" / "paper-wallet.sqlite3").exists()


def test_android_session_vwap_flow_fetches_calculates_and_persists(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace
    import trading_engine.android_app as android_app
    from trading_engine.session_vwap import SessionVWAPResult
    from trading_engine.session_vwap_store import SQLiteSessionVWAPStore

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    captured = start + timedelta(minutes=3, milliseconds=500)
    dataset = SimpleNamespace(
        manifest=SimpleNamespace(
            requested_start=start,
            requested_end=start + timedelta(minutes=3),
            captured_at=captured,
        ),
        bars=(object(), object(), object()),
    )
    calculated = SessionVWAPResult(
        symbol="BTCUSDT",
        session_start=start,
        last_candle_close=start + timedelta(minutes=3, milliseconds=-1),
        candle_count=3,
        base_volume=Decimal("4"),
        value=Decimal("11.25"),
    )
    monkeypatch.setattr(android_app, "fetch_public_ohlcv_session", lambda **kwargs: dataset)
    monkeypatch.setattr(android_app, "calculate_session_vwap", lambda value: calculated)

    response = json.loads(android_app.fetch_and_store_session_vwap(str(tmp_path)))

    assert response["status"] == "READY"
    assert response["execution_authorized"] is False
    saved = SQLiteSessionVWAPStore(
        tmp_path / "trading-inteligente" / "paper-wallet.sqlite3"
    ).snapshot("BTCUSDT", start)
    assert saved["status"] == "READY"
    assert saved["value"] == "11.25"
    assert saved["base_volume"] == "4"
    assert saved["candle_count"] == 3
    assert saved["expected_count"] == 3
    assert saved["captured_at"] == "2026-01-01T00:03:00.500000Z"


def test_failed_android_session_vwap_flow_does_not_persist_partial_data(tmp_path, monkeypatch):
    import trading_engine.android_app as android_app

    monkeypatch.setattr(
        android_app,
        "fetch_public_ohlcv_session",
        lambda **kwargs: (_ for _ in ()).throw(TimeoutError("private network detail")),
    )

    response = json.loads(android_app.fetch_and_store_session_vwap(str(tmp_path)))

    assert response["status"] == "ERROR"
    assert response["session_vwap"] is None
    assert response["execution_authorized"] is False
    assert "private network detail" not in json.dumps(response)
    assert not (tmp_path / "trading-inteligente" / "paper-wallet.sqlite3").exists()


def test_existing_running_analysis_request_is_not_started_twice(tmp_path, monkeypatch):
    from trading_engine.android_app import fetch_and_analyze_market_history
    from trading_engine.local_task_store import SQLiteLocalTaskStore

    prepare_local_database(str(tmp_path))
    database = tmp_path / "trading-inteligente" / "paper-wallet.sqlite3"
    tasks = SQLiteLocalTaskStore(database)
    request_id = "request-running-001"
    task = tasks.create_task(
        "TECHNICAL_ANALYSIS",
        idempotency_key=f"technical-analysis:{request_id}",
    )
    tasks.start_task(task.task_id)

    fetch_calls = []
    monkeypatch.setattr(
        "trading_engine.android_app.fetch_public_ohlcv",
        lambda **kwargs: fetch_calls.append(kwargs),
    )

    response = json.loads(fetch_and_analyze_market_history(
        str(tmp_path), request_id=request_id
    ))

    assert response["status"] == "RUNNING"
    assert response["task_status"] == "RUNNING"
    assert response["task_id"] == task.task_id
    assert fetch_calls == []
    assert len(tasks.list_tasks()) == 1


def test_dashboard_blocks_coordinator_when_five_timeframe_batch_is_missing(tmp_path):
    result = json.loads(dashboard_snapshot(str(tmp_path)))
    coordinated = result["multitimeframe_coordination"]
    assert coordinated["status"] == "BLOCKED"
    assert coordinated["context"] == "UNAVAILABLE"
    assert coordinated["decision"] == "WAIT"
    assert coordinated["strategy_evaluation_enabled"] is False
    assert coordinated["execution_authorized"] is False
    assert result["engine_status"] == "STOPPED"
    assert result["live_trading_enabled"] is False


def test_dashboard_coordinates_only_a_fresh_correlated_sqlite_batch(tmp_path):
    from datetime import datetime, timedelta, timezone
    from trading_engine.technical_analysis_store import SQLiteTechnicalAnalysisStore

    captured = datetime.now(timezone.utc)
    captured_text = captured.isoformat(timespec="microseconds").replace("+00:00", "Z")
    snapshots = []
    for interval in ("1m", "5m", "15m", "1h", "4h"):
        closed = captured - timedelta(seconds=10)
        snapshots.append({
            "status": "READY",
            "symbol": "BTCUSDT",
            "interval": interval,
            "bar_count": 100,
            "last_closed_at": closed.isoformat(timespec="microseconds").replace("+00:00", "Z"),
            "last_close": "45000",
            "indicators": {
                "rsi_14": "35",
                "ema_12": "45001",
                "ema_26": "45002",
                "macd_12_26": "1",
                "macd_signal_9": "1",
                "macd_histogram": "0",
                "directional_structure": "DOWN",
                "directional_pressure": "DOWN",
                "adx_14": "25",
            },
            "recommendation": None,
            "strategy_evaluation_enabled": False,
            "execution_authorized": False,
        })

    store = SQLiteTechnicalAnalysisStore(
        tmp_path / "trading-inteligente" / "paper-wallet.sqlite3"
    )
    store.save_batch(
        snapshots,
        capture_id="dashboard-coordination-001",
        captured_at=captured_text,
    )

    result = json.loads(dashboard_snapshot(str(tmp_path)))
    coordinated = result["multitimeframe_coordination"]

    assert result["multitimeframe_analysis"]["status"] == "READY"
    assert coordinated["status"] == "ANALYZED"
    assert coordinated["context"] == "BEARISH"
    assert coordinated["opportunity_15m"] == "ALIGNED"
    assert coordinated["confirmation_5m"] == "ALIGNED"
    assert coordinated["timing_1m"] == "ALIGNED"
    assert coordinated["decision"] == "WAIT"
    assert coordinated["strategy_evaluation_enabled"] is False
    assert coordinated["execution_authorized"] is False
    assert result["engine_status"] == "STOPPED"
    assert result["live_trading_enabled"] is False


def test_dashboard_does_not_coordinate_a_stale_sqlite_batch(tmp_path):
    from datetime import datetime, timedelta, timezone
    from trading_engine.technical_analysis_store import SQLiteTechnicalAnalysisStore

    captured = datetime.now(timezone.utc) - timedelta(days=2)
    captured_text = captured.isoformat(timespec="microseconds").replace("+00:00", "Z")
    snapshots = []
    for interval in ("1m", "5m", "15m", "1h", "4h"):
        closed = captured - timedelta(seconds=10)
        snapshots.append({
            "status": "READY",
            "symbol": "BTCUSDT",
            "interval": interval,
            "bar_count": 100,
            "last_closed_at": closed.isoformat(timespec="microseconds").replace("+00:00", "Z"),
            "last_close": "45000",
            "indicators": {
                "rsi_14": "35",
                "ema_12": "45001",
                "ema_26": "45002",
                "macd_12_26": "1",
                "macd_signal_9": "1",
                "macd_histogram": "0",
                "directional_structure": "DOWN",
                "directional_pressure": "DOWN",
                "adx_14": "25",
            },
            "recommendation": None,
            "strategy_evaluation_enabled": False,
            "execution_authorized": False,
        })
    store = SQLiteTechnicalAnalysisStore(
        tmp_path / "trading-inteligente" / "paper-wallet.sqlite3"
    )
    store.save_batch(
        snapshots,
        capture_id="dashboard-coordination-stale",
        captured_at=captured_text,
    )

    result = json.loads(dashboard_snapshot(str(tmp_path)))
    coordinated = result["multitimeframe_coordination"]
    assert result["multitimeframe_analysis"]["status"] == "INCOMPLETE"
    assert coordinated["status"] == "BLOCKED"
    assert coordinated["decision"] == "WAIT"
    assert coordinated["strategy_evaluation_enabled"] is False
    assert coordinated["execution_authorized"] is False
    assert result["engine_status"] == "STOPPED"
