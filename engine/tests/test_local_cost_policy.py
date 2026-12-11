from decimal import Decimal

import pytest

from trading_engine.local_cost_policy import LocalCostPolicyError, SQLiteCostPolicyStore


def test_cost_policy_draft_is_versioned_persisted_and_never_approved(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLiteCostPolicyStore(path)
    first = store.create_draft("BTCUSDT", Decimal("0.001"), Decimal("0.0025"))
    reopened = SQLiteCostPolicyStore(path).latest("BTCUSDT")
    second = store.create_draft("BTCUSDT", "0.0011", "0.003")
    assert first["version"] == 1
    assert first["fee_rate"] == "0.001"
    assert first["slippage_buffer_rate"] == "0.0025"
    assert first["status"] == "DRAFT"
    assert first["approved_at"] is None
    assert first["approved_by"] is None
    assert reopened["policy_id"] == first["policy_id"]
    assert second["version"] == 2
    assert store.latest("BTCUSDT")["status"] == "DRAFT"


@pytest.mark.parametrize("fee,slippage", [
    ("-0.1", "0.01"),
    ("1", "0.01"),
    ("0.01", "NaN"),
    ("0.01", "Infinity"),
    ("0.00000000001", "0.01"),
])
def test_cost_policy_rejects_invalid_rates(tmp_path, fee, slippage):
    with pytest.raises(LocalCostPolicyError):
        SQLiteCostPolicyStore(tmp_path / "paper.sqlite3").create_draft("BTCUSDT", fee, slippage)


def test_cost_policy_rejects_non_usdt_market(tmp_path):
    with pytest.raises(LocalCostPolicyError):
        SQLiteCostPolicyStore(tmp_path / "paper.sqlite3").create_draft("BTCBUSD", "0.001", "0.002")
