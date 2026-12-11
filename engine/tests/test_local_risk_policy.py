import json
import sqlite3

import pytest

from trading_engine.android_database import connect_local_database
from trading_engine.local_risk_policy import LocalRiskPolicyError, SQLiteRiskPolicyStore


def draft(store):
    return store.create_draft(
        max_risk_per_trade_percent="0.5",
        max_open_exposure_percent="10",
        max_daily_loss_percent="2",
        max_open_orders=3,
        max_quote_age_seconds=15,
        max_spread_bps="25",
        allowed_symbols=["BTCUSDT", "ETHUSDT"],
        allowed_order_types=["LIMIT", "MARKET"],
    )


def test_risk_policy_draft_is_versioned_persisted_and_not_validated_or_approved(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLiteRiskPolicyStore(path)
    first = draft(store)
    second = draft(store)
    assert first["version"] == 1
    assert second["version"] == 2
    assert first["status"] == "DRAFT"
    assert first["validation_status"] == "PENDING"
    assert first["approved_at"] is None
    assert json.loads(first["allowed_symbols_json"]) == ["BTCUSDT", "ETHUSDT"]
    assert json.loads(first["allowed_order_types_json"]) == ["LIMIT", "MARKET"]
    assert SQLiteRiskPolicyStore(path).latest()["policy_id"] == second["policy_id"]
    assert store.approved() is None


@pytest.mark.parametrize("overrides", [
    {"max_risk_per_trade_percent": "NaN"},
    {"max_open_exposure_percent": "Infinity"},
    {"max_daily_loss_percent": "-0.01"},
    {"max_daily_loss_percent": "100.0001"},
    {"max_spread_bps": "10000.0001"},
    {"max_risk_per_trade_percent": "0.00000000001"},
    {"max_open_orders": 0},
    {"max_open_orders": True},
    {"max_quote_age_seconds": 0},
    {"max_quote_age_seconds": 16},
    {"allowed_symbols": []},
    {"allowed_symbols": ["BTCUSDT", "btcusdt"]},
    {"allowed_symbols": ["BTCBUSD"]},
    {"allowed_order_types": []},
    {"allowed_order_types": ["STOP_LOSS"]},
    {"allowed_order_types": ["LIMIT", "limit"]},
])
def test_risk_policy_rejects_invalid_values(tmp_path, overrides):
    values = dict(
        max_risk_per_trade_percent="0.5",
        max_open_exposure_percent="10",
        max_daily_loss_percent="2",
        max_open_orders=3,
        max_quote_age_seconds=15,
        max_spread_bps="25",
        allowed_symbols=["BTCUSDT"],
        allowed_order_types=["LIMIT"],
    )
    values.update(overrides)
    with pytest.raises(LocalRiskPolicyError):
        SQLiteRiskPolicyStore(tmp_path / "paper.sqlite3").create_draft(**values)


def test_validation_is_separate_from_creation_and_approval_is_audited(tmp_path):
    store = SQLiteRiskPolicyStore(tmp_path / "paper.sqlite3")
    first = draft(store)
    with pytest.raises(LocalRiskPolicyError, match="VALIDATED"):
        store.approve(first["policy_id"], approved_by="Local user", approval_reason="Reviewed.")
    validated = store.validate(first["policy_id"])
    assert validated["validation_status"] == "VALIDATED"
    assert validated["status"] == "DRAFT"
    approved = store.approve(
        first["policy_id"], approved_by="Local user",
        approval_reason="Risk limits explicitly reviewed for PAPER simulation.",
        approved_at="2026-12-11T10:00:00Z",
    )
    assert approved["status"] == "APPROVED"
    assert approved["approved_by"] == "Local user"
    assert store.approved()["policy_id"] == first["policy_id"]
    assert store.approve(
        first["policy_id"], approved_by="Local user",
        approval_reason="Risk limits explicitly reviewed for PAPER simulation.",
    )["status"] == "APPROVED"
    with pytest.raises(LocalRiskPolicyError, match="inmutable"):
        store.approve(first["policy_id"], approved_by="Local user", approval_reason="Changed.")


def test_new_approved_version_retires_previous_atomically_and_content_is_immutable(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLiteRiskPolicyStore(path)
    first = draft(store)
    store.validate(first["policy_id"])
    store.approve(first["policy_id"], approved_by="Local user", approval_reason="First review.")
    second = draft(store)
    store.validate(second["policy_id"])
    store.approve(second["policy_id"], approved_by="Local user", approval_reason="Second review.")
    assert store.approved()["policy_id"] == second["policy_id"]
    connection = connect_local_database(path)
    try:
        statuses = {
            row["policy_id"]: row["status"]
            for row in connection.execute(
                "SELECT policy_id,status FROM paper_local_risk_policies"
            ).fetchall()
        }
        assert statuses == {first["policy_id"]: "RETIRED", second["policy_id"]: "APPROVED"}
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE paper_local_risk_policies SET max_open_orders=99 WHERE policy_id=?",
                (second["policy_id"],),
            )
    finally:
        connection.close()


def test_stale_risk_policy_cannot_be_validated_or_approved_after_newer_draft(tmp_path):
    store = SQLiteRiskPolicyStore(tmp_path / "paper.sqlite3")
    older = draft(store)
    store.validate(older["policy_id"])
    newer = draft(store)
    assert newer["version"] > older["version"]
    with pytest.raises(LocalRiskPolicyError, match="más reciente"):
        store.validate(older["policy_id"])
    with pytest.raises(LocalRiskPolicyError, match="más reciente"):
        store.approve(older["policy_id"], approved_by="Local user", approval_reason="Stale review.")
    assert store.approved() is None
    assert store.latest()["policy_id"] == newer["policy_id"]


def test_older_approved_risk_policy_is_not_active_after_newer_draft(tmp_path):
    store = SQLiteRiskPolicyStore(tmp_path / "paper.sqlite3")
    first = draft(store)
    store.validate(first["policy_id"])
    store.approve(first["policy_id"], approved_by="Local user", approval_reason="Initial review.")
    newer = draft(store)
    assert newer["version"] > first["version"]
    assert store.approved() is None


def test_database_does_not_allow_approval_without_validation(tmp_path):
    store = SQLiteRiskPolicyStore(tmp_path / "paper.sqlite3")
    item = draft(store)
    connection = connect_local_database(store.database_path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """UPDATE paper_local_risk_policies SET status='APPROVED',
                approved_at='2026-12-11T10:00:00Z',approved_by='User',
                approval_reason='Bypass validation' WHERE policy_id=?""",
                (item["policy_id"],),
            )
    finally:
        connection.close()
