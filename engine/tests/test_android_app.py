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
