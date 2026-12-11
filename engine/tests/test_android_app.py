from decimal import Decimal
import json

import pytest

from trading_engine.android_app import create_paper_wallet, dashboard_snapshot


def test_dashboard_does_not_invent_wallet_balance(tmp_path):
    result = json.loads(dashboard_snapshot(str(tmp_path)))
    assert result["mode"] == "PAPER"
    assert result["engine_status"] == "STOPPED"
    assert result["live_trading_enabled"] is False
    assert result["connected"] is False
    assert result["wallet"]["status"] == "NOT_INITIALIZED"
    assert result["wallet"]["balance"] is None
    assert result["market_data_status"] == "NOT_CONNECTED"
    assert result["analysis_status"] == "BLOCKED"
    assert result["analysis"]["recommendation"] is None
    assert result["analysis"]["execution_authorized"] is False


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
    from datetime import datetime, timezone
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
