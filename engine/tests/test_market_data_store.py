from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trading_engine.market_data_store import MarketDataStoreError, SQLiteMarketDataStore


def _quote(at=None, **changes):
    source = at or datetime.now(timezone.utc)
    received = source + timedelta(milliseconds=10)
    item = {
        "status": "FRESH",
        "provider": "BINANCE_SPOT",
        "symbol": "BTCUSDT",
        "bid": "65000.12000000",
        "ask": "65000.13000000",
        "last": "65000.12500000",
        "source_event_at": source.isoformat(),
        "received_at": received.isoformat(),
        "age_ms": 10,
    }
    item.update(changes)
    return item


def test_saves_latest_quote_with_exact_decimal_values_and_feed_health(tmp_path):
    store = SQLiteMarketDataStore(tmp_path / "market.sqlite3")

    assert store.save_quote(_quote()) == "SAVED"
    snapshot = store.snapshot("BTCUSDT")

    assert snapshot["latest_quote"]["bid"] == "65000.12"
    assert snapshot["latest_quote"]["ask"] == "65000.13"
    assert snapshot["latest_quote"]["last"] == "65000.125"
    assert snapshot["feed_health"]["status"] == "FRESH"
    assert snapshot["feed_health"]["consecutive_errors"] == 0


def test_reopen_preserves_quote_and_feed_health(tmp_path):
    path = tmp_path / "market.sqlite3"
    SQLiteMarketDataStore(path).save_quote(_quote())

    reopened = SQLiteMarketDataStore(path).snapshot("BTCUSDT")

    assert reopened["latest_quote"] is not None
    assert reopened["feed_health"]["status"] == "FRESH"


def test_duplicate_and_out_of_order_events_do_not_replace_latest_quote(tmp_path):
    store = SQLiteMarketDataStore(tmp_path / "market.sqlite3")
    now = datetime.now(timezone.utc)
    assert store.save_quote(_quote(now)) == "SAVED"
    assert store.save_quote(_quote(now, last="65000.12")) == "DUPLICATE"
    assert store.save_quote(_quote(now - timedelta(seconds=1), last="64000")) == "OUT_OF_ORDER"

    snapshot = store.snapshot("BTCUSDT")
    assert snapshot["latest_quote"]["last"] == "65000.125"


def test_failure_updates_health_but_preserves_last_good_quote(tmp_path):
    store = SQLiteMarketDataStore(tmp_path / "market.sqlite3")
    store.save_quote(_quote())
    store.record_failure("BTCUSDT", "TimeoutError")

    snapshot = store.snapshot("BTCUSDT")
    assert snapshot["latest_quote"]["last"] == "65000.125"
    assert snapshot["feed_health"]["status"] == "ERROR"
    assert snapshot["feed_health"]["last_error_code"] == "TIMEOUTERROR"
    assert snapshot["feed_health"]["consecutive_errors"] == 1


def test_success_after_failure_resets_error_counter(tmp_path):
    store = SQLiteMarketDataStore(tmp_path / "market.sqlite3")
    store.record_failure("BTCUSDT", "TimeoutError")
    store.save_quote(_quote())

    health = store.snapshot("BTCUSDT")["feed_health"]
    assert health["status"] == "FRESH"
    assert health["consecutive_errors"] == 0
    assert health["last_error_code"] is None


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "STALE"},
        {"bid": "0"},
        {"ask": "NaN"},
        {"bid": "65001", "ask": "65000"},
        {"age_ms": 15001},
        {"symbol": "BTC/USDT"},
    ],
)
def test_rejects_invalid_quotes_without_persisting(changes, tmp_path):
    store = SQLiteMarketDataStore(tmp_path / "market.sqlite3")
    with pytest.raises(MarketDataStoreError):
        store.save_quote(_quote(**changes))
    assert store.snapshot("BTCUSDT")["latest_quote"] is None


def test_default_health_is_not_connected(tmp_path):
    snapshot = SQLiteMarketDataStore(tmp_path / "market.sqlite3").snapshot("BTCUSDT")
    assert snapshot["latest_quote"] is None
    assert snapshot["feed_health"]["status"] == "NOT_CONNECTED"


def test_reopened_quote_becomes_stale_after_freshness_window(tmp_path):
    path = tmp_path / "market.sqlite3"
    store = SQLiteMarketDataStore(path)
    store.save_quote(_quote())
    old = (datetime.now(timezone.utc) - timedelta(seconds=20)).isoformat()
    import sqlite3
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE market_quote_latest SET source_event_at=? WHERE symbol='BTCUSDT'",
            (old,),
        )
    snapshot = store.snapshot("BTCUSDT")
    assert snapshot["latest_quote"]["status"] == "STALE"
    assert snapshot["latest_quote"]["age_ms"] >= 20000
    assert snapshot["feed_health"]["status"] == "STALE"



def test_duplicate_and_out_of_order_quotes_do_not_recover_a_failed_feed(tmp_path):
    store = SQLiteMarketDataStore(tmp_path / "market.sqlite3")
    now = datetime.now(timezone.utc)
    assert store.save_quote(_quote(now)) == "SAVED"
    store.record_failure("BTCUSDT", "TimeoutError")

    assert store.save_quote(_quote(now)) == "DUPLICATE"
    assert store.save_quote(_quote(now - timedelta(seconds=1))) == "OUT_OF_ORDER"

    snapshot = store.snapshot("BTCUSDT")
    assert snapshot["latest_quote"]["last"] == "65000.125"
    assert snapshot["feed_health"]["status"] == "ERROR"
    assert snapshot["feed_health"]["consecutive_errors"] == 1


def test_newer_valid_quote_recovers_feed_after_failure_and_restores_readiness(tmp_path):
    from trading_engine.market_analysis import evaluate_market_data_readiness

    store = SQLiteMarketDataStore(tmp_path / "market.sqlite3")
    now = datetime.now(timezone.utc)
    assert store.save_quote(_quote(now)) == "SAVED"
    store.record_failure("BTCUSDT", "TimeoutError")

    failed_snapshot = store.snapshot("BTCUSDT")
    assert evaluate_market_data_readiness(failed_snapshot)["status"] == "BLOCKED"

    newer = _quote(now + timedelta(seconds=1), last="65001.25")
    assert store.save_quote(newer) == "SAVED"

    recovered_snapshot = store.snapshot("BTCUSDT")
    assert recovered_snapshot["latest_quote"]["last"] == "65001.25"
    assert recovered_snapshot["feed_health"]["status"] == "FRESH"
    assert recovered_snapshot["feed_health"]["consecutive_errors"] == 0
    assert evaluate_market_data_readiness(recovered_snapshot)["status"] == "DATA_READY"
