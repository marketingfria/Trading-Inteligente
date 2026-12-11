from decimal import Decimal

import pytest

from trading_engine.local_cost_policy import LocalCostPolicyError, SQLiteCostPolicyStore
from trading_engine.android_database import connect_local_database
import sqlite3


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

def test_cost_policy_approval_is_explicit_audited_and_retires_previous_version(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLiteCostPolicyStore(path)
    first = store.create_draft("BTCUSDT", "0.001", "0.002")
    with pytest.raises(LocalCostPolicyError, match="obligatorios"):
        store.approve(first["policy_id"], approved_by="", approval_reason="")
    approved = store.approve(
        first["policy_id"], approved_by="Local user",
        approval_reason="Rates checked against the user's current fee tier.",
        approved_at="2026-12-11T10:00:00Z",
    )
    assert approved["status"] == "APPROVED"
    assert approved["approved_by"] == "Local user"
    assert store.approved("BTCUSDT")["policy_id"] == first["policy_id"]
    assert store.approve(
        first["policy_id"], approved_by="Local user",
        approval_reason="Rates checked against the user's current fee tier.",
    )["status"] == "APPROVED"

    second = store.create_draft("BTCUSDT", "0.0012", "0.0025")
    latest = store.approve(
        second["policy_id"], approved_by="Local user",
        approval_reason="Updated fee tier and simulation buffer reviewed.",
    )
    assert latest["status"] == "APPROVED"
    assert store.approved("BTCUSDT")["policy_id"] == second["policy_id"]
    connection = connect_local_database(path)
    try:
        statuses = {
            row["policy_id"]: row["status"]
            for row in connection.execute(
                "SELECT policy_id,status FROM paper_local_cost_policies"
            ).fetchall()
        }
        assert statuses == {
            first["policy_id"]: "RETIRED",
            second["policy_id"]: "APPROVED",
        }
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """UPDATE paper_local_cost_policies SET approval_reason='changed'
                WHERE policy_id=?""", (second["policy_id"],)
            )
    finally:
        connection.close()


def test_stale_cost_policy_cannot_be_approved_after_newer_draft(tmp_path):
    store = SQLiteCostPolicyStore(tmp_path / "paper.sqlite3")
    older = store.create_draft("BTCUSDT", "0.001", "0.002")
    newer = store.create_draft("BTCUSDT", "0.0012", "0.0025")
    with pytest.raises(LocalCostPolicyError, match="más reciente"):
        store.approve(older["policy_id"], approved_by="Local user", approval_reason="Stale review.")
    assert store.approved("BTCUSDT") is None
    assert store.latest("BTCUSDT")["policy_id"] == newer["policy_id"]


def test_older_approved_cost_policy_is_not_active_after_newer_draft(tmp_path):
    store = SQLiteCostPolicyStore(tmp_path / "paper.sqlite3")
    first = store.create_draft("BTCUSDT", "0.001", "0.002")
    store.approve(first["policy_id"], approved_by="Local user", approval_reason="Initial review.")
    newer = store.create_draft("BTCUSDT", "0.0012", "0.0025")
    assert newer["version"] > first["version"]
    assert store.approved("BTCUSDT") is None


def test_cost_policy_approval_cannot_be_reused_with_different_audit_reason(tmp_path):
    store = SQLiteCostPolicyStore(tmp_path / "paper.sqlite3")
    draft = store.create_draft("BTCUSDT", "0.001", "0.002")
    store.approve(draft["policy_id"], approved_by="Local user", approval_reason="Reviewed.")
    with pytest.raises(LocalCostPolicyError, match="inmutable"):
        store.approve(draft["policy_id"], approved_by="Local user", approval_reason="Different reason.")
