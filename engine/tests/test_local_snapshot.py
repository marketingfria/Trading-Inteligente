from datetime import datetime, timedelta, timezone
from decimal import Decimal
import sqlite3

import pytest

from trading_engine.android_database import connect_local_database
from trading_engine.local_store import SQLitePaperStore
from trading_engine.market_data_store import SQLiteMarketDataStore
from trading_engine.local_order_store import SQLitePaperOrderStore
from trading_engine.domain_contracts import CreatePaperOrder
from trading_engine.local_snapshot import LocalSnapshotError, read_local_snapshot
from trading_engine.session_vwap_store import SessionVWAPRecord, SQLiteSessionVWAPStore


def _quote(at=None, symbol="BTCUSDT"):
    source = at or datetime.now(timezone.utc)
    return {
        "status": "FRESH", "provider": "BINANCE_SPOT", "symbol": symbol,
        "bid": "65000", "ask": "65001", "last": "65000.5",
        "source_event_at": source.isoformat(),
        "received_at": (source + timedelta(milliseconds=10)).isoformat(),
        "age_ms": 10,
    }


def _database(tmp_path):
    return tmp_path / "trading-inteligente" / "paper-wallet.sqlite3"


def test_snapshot_reads_wallet_market_and_orders_from_one_database(tmp_path):
    path = _database(tmp_path)
    SQLitePaperStore(path).create_portfolio("1000", idempotency_key="snapshot-wallet-001")
    SQLiteMarketDataStore(path).save_quote(_quote())
    SQLitePaperOrderStore(path).create(CreatePaperOrder(
        symbol="BTCUSDT", side="LONG", trade_action="BUY", order_type="LIMIT",
        quantity=Decimal("0.001"), stop_price=Decimal("60000"), limit_price=Decimal("65000"),
        idempotency_key="snapshot-order-001",
    ))

    snapshot = read_local_snapshot(path)

    assert snapshot.portfolio["ledger_balance"] == "1000"
    assert snapshot.market_data["latest_quote"]["last"] == "65000.5"
    assert snapshot.market_data["feed_health"]["status"] == "FRESH"
    assert len(snapshot.orders) == 1
    assert snapshot.orders[0]["status"] == "AWAITING_PRICE"
    assert snapshot.unavailable_domains == ("cash_reservations", "fills", "asset_inventory")


def test_reader_keeps_one_wal_snapshot_when_writer_commits_mid_read(tmp_path, monkeypatch):
    import trading_engine.local_snapshot as reader

    path = _database(tmp_path)
    SQLiteMarketDataStore(path).save_quote(_quote())
    original = reader._read_market_data
    changed = False

    def write_after_snapshot(connection, symbol, now):
        nonlocal changed
        result = original(connection, symbol, now)
        if not changed:
            changed = True
            writer = connect_local_database(path)
            try:
                writer.execute("BEGIN IMMEDIATE")
                writer.execute(
                    "UPDATE market_quote_latest SET last='66000' WHERE symbol='BTCUSDT'"
                )
                writer.commit()
            finally:
                writer.close()
        return result

    monkeypatch.setattr(reader, "_read_market_data", write_after_snapshot)
    first = reader.read_local_snapshot(path)
    monkeypatch.setattr(reader, "_read_market_data", original)
    second = reader.read_local_snapshot(path)

    assert first.market_data["latest_quote"]["last"] == "65000.5"
    assert second.market_data["latest_quote"]["last"] == "66000"


def test_stale_derivation_does_not_write_feed_health(tmp_path):
    path = _database(tmp_path)
    SQLiteMarketDataStore(path).save_quote(_quote(datetime.now(timezone.utc) - timedelta(seconds=20)))

    snapshot = read_local_snapshot(path)

    assert snapshot.market_data["latest_quote"]["status"] == "STALE"
    assert snapshot.market_data["feed_health"]["status"] == "STALE"
    connection = connect_local_database(path)
    try:
        persisted = connection.execute(
            "SELECT status FROM market_feed_health WHERE symbol='BTCUSDT'"
        ).fetchone()["status"]
    finally:
        connection.close()
    assert persisted == "FRESH"


def test_missing_lifecycle_blocks_entire_snapshot(tmp_path):
    path = _database(tmp_path)
    SQLitePaperStore(path).create_portfolio("1000", idempotency_key="snapshot-wallet-002")
    order = SQLitePaperOrderStore(path).create(CreatePaperOrder(
        symbol="BTCUSDT", side="LONG", trade_action="BUY", order_type="LIMIT",
        quantity=Decimal("0.001"), stop_price=Decimal("60000"), limit_price=Decimal("65000"),
        idempotency_key="snapshot-order-002",
    ))
    connection = connect_local_database(path)
    try:
        connection.execute("DELETE FROM paper_local_order_lifecycle WHERE order_id=?", (order.order_id,))
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(LocalSnapshotError, match="lifecycle"):
        read_local_snapshot(path)


def test_snapshot_rollback_discards_partial_result(tmp_path, monkeypatch):
    import trading_engine.local_snapshot as reader

    path = _database(tmp_path)
    SQLitePaperStore(path).create_portfolio("1000", idempotency_key="snapshot-rollback-001")
    observed = {}
    original_connect = reader.connect_local_database_readonly

    def tracked_connect(*args, **kwargs):
        connection = original_connect(*args, **kwargs)
        observed["connection"] = connection
        return connection

    def fail_after_read(connection, symbol, now):
        raise LocalSnapshotError("injected read failure")

    monkeypatch.setattr(reader, "connect_local_database_readonly", tracked_connect)
    monkeypatch.setattr(reader, "_read_market_data", fail_after_read)
    with pytest.raises(LocalSnapshotError, match="injected"):
        reader.read_local_snapshot(path)
    with pytest.raises(sqlite3.ProgrammingError):
        observed["connection"].execute("SELECT 1")



def test_snapshot_opens_database_without_running_migrations(tmp_path, monkeypatch):
    import trading_engine.android_database as database
    import trading_engine.local_snapshot as reader

    path = _database(tmp_path)
    SQLitePaperStore(path).create_portfolio("1000", idempotency_key="snapshot-readonly-001")

    def migrations_must_not_run(*args, **kwargs):
        raise AssertionError("El lector no debe ejecutar migraciones.")

    monkeypatch.setattr(database, "migrate_database", migrations_must_not_run)
    snapshot = reader.read_local_snapshot(path)
    assert snapshot.portfolio["ledger_balance"] == "1000"


def test_readonly_connection_enforces_query_only_and_uses_requested_busy_timeout(tmp_path):
    from trading_engine.android_database import connect_local_database_readonly

    path = _database(tmp_path)
    SQLitePaperStore(path).create_portfolio("1000", idempotency_key="snapshot-readonly-002")
    connection = connect_local_database_readonly(path, timeout_seconds=2.5)
    try:
        assert connection.execute("PRAGMA query_only").fetchone()[0] == 1
        assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 2500
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            connection.execute("UPDATE paper_portfolios SET currency='USDT'")
    finally:
        connection.close()


def test_readonly_connection_rejects_database_with_pending_migration(tmp_path):
    from trading_engine.android_database import (
        LocalDatabaseError, connect_local_database,
        connect_local_database_readonly,
    )

    path = _database(tmp_path)
    connection = connect_local_database(path)
    try:
        # Simulate a schema whose user_version is behind the current migrations.
        # Keep the objects intact: SQLite owns their trigger/index dependencies.
        connection.execute("PRAGMA user_version = 7")
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(LocalDatabaseError, match="necesita migración"):
        connect_local_database_readonly(path)



def test_snapshot_is_deeply_immutable(tmp_path):
    path = _database(tmp_path)
    SQLitePaperStore(path).create_portfolio("1000", idempotency_key="snapshot-immutable-001")
    SQLiteMarketDataStore(path).save_quote(_quote())
    snapshot = read_local_snapshot(path)

    with pytest.raises(TypeError):
        snapshot.market_data["latest_quote"]["last"] = "1"
    with pytest.raises(TypeError):
        snapshot.portfolio["ledger_balance"] = "0"


@pytest.mark.parametrize(
    "received_offset_ms",
    [-4000, 20000],
)
def test_snapshot_rejects_incoherent_quote_source_and_receive_timestamps(
    tmp_path, received_offset_ms
):
    path = _database(tmp_path)
    quote = _quote()
    SQLiteMarketDataStore(path).save_quote(quote)
    connection = connect_local_database(path)
    try:
        received = datetime.fromisoformat(quote["source_event_at"]) + timedelta(
            milliseconds=received_offset_ms
        )
        connection.execute(
            "UPDATE market_quote_latest SET received_at=? WHERE symbol='BTCUSDT'",
            (received.isoformat(),),
        )
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(LocalSnapshotError, match="cotización persistida es inválida"):
        read_local_snapshot(path)


def test_snapshot_rejects_quote_received_in_future(tmp_path):
    path = _database(tmp_path)
    quote = _quote()
    SQLiteMarketDataStore(path).save_quote(quote)
    connection = connect_local_database(path)
    try:
        future = datetime.now(timezone.utc) + timedelta(seconds=10)
        connection.execute(
            "UPDATE market_quote_latest SET received_at=? WHERE symbol='BTCUSDT'",
            (future.isoformat(),),
        )
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(LocalSnapshotError, match="cotización persistida es inválida"):
        read_local_snapshot(path)



def test_snapshot_uses_ledger_append_order_not_mutable_timestamp_order(tmp_path):
    path = _database(tmp_path)
    wallet = SQLitePaperStore(path)
    wallet.create_portfolio("1000", idempotency_key="snapshot-ledger-order-001")
    wallet.post_cash_movement(
        "DEPOSIT", "25", idempotency_key="snapshot-ledger-order-002"
    )
    connection = connect_local_database(path)
    try:
        # Simulate damaged metadata timestamps in a disposable test database.
        connection.execute("DROP TRIGGER paper_ledger_no_update")
        connection.execute(
            """
            UPDATE paper_ledger_entries
            SET created_at='2000-01-01T00:00:00+00:00'
            WHERE entry_type='INITIAL_DEPOSIT'
            """
        )
        connection.commit()
    finally:
        connection.close()

    snapshot = read_local_snapshot(path)
    assert snapshot.portfolio["ledger_balance"] == "1025"
    assert snapshot.portfolio["initial_deposit_count"] == 1



def test_snapshot_reads_market_rules_costs_and_quotes_per_order_symbol(tmp_path):
    import json
    from trading_engine.local_cost_policy import SQLiteCostPolicyStore
    from trading_engine.market_rules import parse_binance_spot_market_rule, SQLiteMarketRulesStore

    path = _database(tmp_path)
    SQLitePaperStore(path).create_portfolio("1000", idempotency_key="snapshot-multisymbol-wallet")
    market_data = SQLiteMarketDataStore(path)
    market_data.save_quote(_quote(symbol="BTCUSDT"))
    market_data.save_quote(_quote(
        datetime.now(timezone.utc) - timedelta(seconds=20), symbol="ETHUSDT"
    ))

    orders = SQLitePaperOrderStore(path)
    for symbol, key in (("BTCUSDT", "snapshot-multisymbol-btc"), ("ETHUSDT", "snapshot-multisymbol-eth")):
        orders.create(CreatePaperOrder(
            symbol=symbol, side="LONG", trade_action="BUY", order_type="LIMIT",
            quantity=Decimal("0.001"), stop_price=Decimal("1"), limit_price=Decimal("2"),
            idempotency_key=key,
        ))

    costs = SQLiteCostPolicyStore(path)
    btc_cost = costs.create_draft("BTCUSDT", "0.001", "0.002")
    eth_cost = costs.create_draft("ETHUSDT", "0.003", "0.004")

    def rule_payload(symbol, base, tick):
        return {
            "symbols": [{
                "symbol": symbol, "status": "TRADING", "isSpotTradingAllowed": True,
                "baseAsset": base, "quoteAsset": "USDT",
                "filters": [
                    {"filterType": "PRICE_FILTER", "tickSize": tick, "minPrice": "0", "maxPrice": "0"},
                    {"filterType": "LOT_SIZE", "stepSize": "0.001", "minQty": "0.001", "maxQty": "1000"},
                    {"filterType": "MIN_NOTIONAL", "minNotional": "5", "applyToMarket": True, "avgPriceMins": 5},
                ],
            }]
        }

    rules = SQLiteMarketRulesStore(path)
    for symbol, base, tick in (("BTCUSDT", "BTC", "0.01"), ("ETHUSDT", "ETH", "0.1")):
        parsed = parse_binance_spot_market_rule(
            json.dumps(rule_payload(symbol, base, tick)).encode("utf-8"), symbol
        )
        rules.save(parsed)

    snapshot = read_local_snapshot(path)

    assert set(snapshot.symbol_data) == {"BTCUSDT", "ETHUSDT"}
    assert snapshot.symbol_data["BTCUSDT"]["market_data"]["latest_quote"]["status"] == "FRESH"
    assert snapshot.symbol_data["ETHUSDT"]["market_data"]["latest_quote"]["status"] == "STALE"
    assert snapshot.symbol_data["BTCUSDT"]["cost_policies"][0]["policy_id"] == btc_cost["policy_id"]
    assert snapshot.symbol_data["ETHUSDT"]["cost_policies"][0]["policy_id"] == eth_cost["policy_id"]
    assert snapshot.symbol_data["BTCUSDT"]["market_rules"][0]["tick_size"] == "0.01"
    assert snapshot.symbol_data["ETHUSDT"]["market_rules"][0]["tick_size"] == "0.1"
    assert snapshot.market_data["latest_quote"]["symbol"] == "BTCUSDT"
    assert snapshot.market_rules[0]["symbol"] == "BTCUSDT"
    assert snapshot.cost_policies[0]["symbol"] == "BTCUSDT"


def test_snapshot_marks_missing_quote_for_order_symbol_not_connected(tmp_path):
    path = _database(tmp_path)
    SQLitePaperStore(path).create_portfolio("1000", idempotency_key="snapshot-multisymbol-missing-wallet")
    SQLiteMarketDataStore(path).save_quote(_quote(symbol="BTCUSDT"))
    SQLitePaperOrderStore(path).create(CreatePaperOrder(
        symbol="ETHUSDT", side="LONG", trade_action="BUY", order_type="LIMIT",
        quantity=Decimal("0.001"), stop_price=Decimal("1"), limit_price=Decimal("2"),
        idempotency_key="snapshot-multisymbol-missing-eth",
    ))

    snapshot = read_local_snapshot(path)

    assert snapshot.symbol_data["ETHUSDT"]["market_data"]["latest_quote"] is None
    assert snapshot.symbol_data["ETHUSDT"]["market_data"]["feed_health"]["status"] == "NOT_CONNECTED"
    assert snapshot.symbol_data["BTCUSDT"]["market_data"]["latest_quote"]["status"] == "FRESH"


def test_snapshot_exposes_persisted_ema50_ema200_and_atr14(tmp_path):
    from trading_engine.technical_analysis_store import SQLiteTechnicalAnalysisStore

    path = _database(tmp_path)
    analysis = {
        "status": "READY",
        "symbol": "BTCUSDT",
        "interval": "1m",
        "bar_count": 500,
        "last_closed_at": datetime.now(timezone.utc).isoformat(),
        "last_close": "65000",
        "indicators": {
            "rsi_14": "55",
            "ema_12": "65001",
            "ema_26": "64999",
            "ema_50": "64990",
            "ema_200": "64800",
            "atr_14": "125.5",
            "di_plus_14": "22.5",
            "di_minus_14": "8.5",
            "dx_14": "45",
            "adx_14": "31.25",
            "bollinger_middle_20": "65000",
            "bollinger_upper_20_2": "65200",
            "bollinger_lower_20_2": "64800",
            "volume_base_last": "12.5",
            "volume_base_sma20_previous": "10",
            "relative_volume20": "1.25",
            "volume_status": "READY",
            "range_high20": "65200",
            "range_low20": "64800",
            "range_position": "INSIDE_PRIOR_RANGE",
            "macd_12_26": "2",
            "macd_signal_9": "1",
            "macd_histogram": "1",
        },
        "recommendation": None,
        "strategy_evaluation_enabled": False,
        "execution_authorized": False,
    }
    capture_time = datetime.now(timezone.utc)
    analysis["last_closed_at"] = (capture_time - timedelta(seconds=30)).isoformat()
    batch = tuple(
        {**analysis, "interval": interval}
        for interval in ("1m", "5m", "15m")
    )
    SQLiteTechnicalAnalysisStore(path).save_batch(
        batch, capture_id="snapshot-coordinated-001", captured_at=capture_time.isoformat()
    )

    snapshot = read_local_snapshot(path, now=capture_time)

    assert snapshot.technical_analysis_batch["status"] == "READY"
    assert snapshot.technical_analysis_batch["capture_id"] == "snapshot-coordinated-001"
    assert tuple(item["interval"] for item in snapshot.technical_analysis_batch["intervals"]) == ("1m", "5m", "15m")
    assert len(snapshot.technical_analysis) == 1
    stored = snapshot.technical_analysis[0]
    assert stored["freshness_status"] == "FRESH"
    assert stored["indicators"]["ema_50"] == "64990"
    assert stored["indicators"]["ema_200"] == "64800"
    assert stored["indicators"]["atr_14"] == "125.5"
    assert stored["indicators"]["di_plus_14"] == "22.5"
    assert stored["indicators"]["di_minus_14"] == "8.5"
    assert stored["indicators"]["dx_14"] == "45"
    assert stored["indicators"]["adx_14"] == "31.25"
    assert stored["indicators"]["bollinger_middle_20"] == "65000"
    assert stored["indicators"]["bollinger_upper_20_2"] == "65200"
    assert stored["indicators"]["bollinger_lower_20_2"] == "64800"
    assert stored["indicators"]["volume_base_last"] == "12.5"
    assert stored["indicators"]["volume_base_sma20_previous"] == "10"
    assert stored["indicators"]["relative_volume20"] == "1.25"
    assert stored["indicators"]["volume_status"] == "READY"
    assert stored["indicators"]["range_high20"] == "65200"
    assert stored["indicators"]["range_low20"] == "64800"
    assert stored["indicators"]["range_position"] == "INSIDE_PRIOR_RANGE"
    assert stored["recommendation"] is None
    assert stored["strategy_evaluation_enabled"] is False
    assert stored["execution_authorized"] is False


def _vwap_record(*, captured_at=None, value="65432.12345678", symbol="BTCUSDT"):
    session_start = datetime(2026, 12, 11, tzinfo=timezone.utc)
    return SessionVWAPRecord(
        symbol=symbol,
        session_start=session_start,
        status="READY",
        captured_at=captured_at or datetime(2026, 12, 11, 12, 0, 30, tzinfo=timezone.utc),
        candle_count=720,
        expected_count=720,
        base_volume=Decimal("12.500"),
        last_candle_close=datetime(
            2026, 12, 11, 11, 59, 59, 999000, tzinfo=timezone.utc
        ),
        value=Decimal(value),
    )


def test_snapshot_exposes_only_fresh_current_session_vwap(tmp_path):
    path = _database(tmp_path)
    store = SQLiteSessionVWAPStore(path)
    store.save(_vwap_record())
    fresh = read_local_snapshot(
        path, now=datetime(2026, 12, 11, 12, 0, 30, tzinfo=timezone.utc)
    )
    assert fresh.session_vwap["status"] == "READY"
    assert fresh.session_vwap["freshness_status"] == "FRESH"
    assert fresh.session_vwap["value"] == "65432.12345678"
    assert fresh.symbol_data["BTCUSDT"]["session_vwap"]["value"] == "65432.12345678"

    stale = read_local_snapshot(
        path, now=datetime(2026, 12, 11, 12, 1, 30, tzinfo=timezone.utc)
    )
    assert stale.session_vwap["status"] == "READY"
    assert stale.session_vwap["freshness_status"] == "STALE"
    assert stale.session_vwap["value"] is None


def test_snapshot_reads_vwap_for_each_order_symbol(tmp_path):
    path = _database(tmp_path)
    SQLitePaperStore(path).create_portfolio("1000", idempotency_key="snapshot-vwap-wallet")
    SQLitePaperOrderStore(path).create(CreatePaperOrder(
        symbol="ETHUSDT", side="LONG", trade_action="BUY", order_type="LIMIT",
        quantity=Decimal("0.001"), stop_price=Decimal("1"), limit_price=Decimal("2"),
        idempotency_key="snapshot-vwap-eth-order",
    ))
    store = SQLiteSessionVWAPStore(path)
    store.save(_vwap_record())
    store.save(_vwap_record(symbol="ETHUSDT", value="3000"))
    snapshot = read_local_snapshot(
        path, now=datetime(2026, 12, 11, 12, 0, 30, tzinfo=timezone.utc)
    )
    assert snapshot.symbol_data["BTCUSDT"]["session_vwap"]["value"] == "65432.12345678"
    assert snapshot.symbol_data["ETHUSDT"]["session_vwap"]["value"] == "3000"


def test_snapshot_reads_vwap_in_same_wal_transaction_as_market_data(tmp_path, monkeypatch):
    import trading_engine.local_snapshot as reader

    path = _database(tmp_path)
    SQLiteMarketDataStore(path).save_quote(_quote(
        datetime(2026, 12, 11, 12, 0, 20, tzinfo=timezone.utc)
    ))
    store = SQLiteSessionVWAPStore(path)
    store.save(_vwap_record())
    original = reader._read_market_data
    changed = False

    def write_vwap_after_snapshot(connection, symbol, now):
        nonlocal changed
        result = original(connection, symbol, now)
        if not changed:
            changed = True
            store.save(_vwap_record(
                captured_at=datetime(2026, 12, 11, 12, 0, 40, tzinfo=timezone.utc),
                value="65500",
            ))
        return result

    monkeypatch.setattr(reader, "_read_market_data", write_vwap_after_snapshot)
    first = reader.read_local_snapshot(
        path, now=datetime(2026, 12, 11, 12, 0, 45, tzinfo=timezone.utc)
    )
    monkeypatch.setattr(reader, "_read_market_data", original)
    second = reader.read_local_snapshot(
        path, now=datetime(2026, 12, 11, 12, 0, 45, tzinfo=timezone.utc)
    )
    assert first.session_vwap["value"] == "65432.12345678"
    assert second.session_vwap["value"] == "65500"


def test_snapshot_rejects_corrupt_ready_vwap_value(tmp_path):
    path = _database(tmp_path)
    SQLiteSessionVWAPStore(path).save(_vwap_record())
    connection = connect_local_database(path)
    try:
        connection.execute(
            "UPDATE market_session_vwap_latest SET value='not-a-decimal'"
        )
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(LocalSnapshotError, match="VWAP de sesión persistido es inválido"):
        read_local_snapshot(
            path, now=datetime(2026, 12, 11, 12, 0, 30, tzinfo=timezone.utc)
        )


def test_snapshot_exposes_no_volume_state_without_zero_or_old_value(tmp_path):
    path = _database(tmp_path)
    record = SessionVWAPRecord(
        symbol="BTCUSDT",
        session_start=datetime(2026, 12, 11, tzinfo=timezone.utc),
        status="NO_VOLUME",
        captured_at=datetime(2026, 12, 11, 12, 0, 30, tzinfo=timezone.utc),
        candle_count=720,
        expected_count=720,
        base_volume=Decimal("0"),
        last_candle_close=datetime(
            2026, 12, 11, 11, 59, 59, 999000, tzinfo=timezone.utc
        ),
        value=None,
    )
    SQLiteSessionVWAPStore(path).save(record)

    snapshot = read_local_snapshot(
        path, now=datetime(2026, 12, 11, 12, 0, 30, tzinfo=timezone.utc)
    )

    assert snapshot.session_vwap["status"] == "NO_VOLUME"
    assert snapshot.session_vwap["freshness_status"] == "NO_VOLUME"
    assert snapshot.session_vwap["value"] is None
    assert snapshot.session_vwap["base_volume"] == "0"


def test_snapshot_never_reuses_previous_utc_session_vwap_after_day_rollover(tmp_path):
    path = _database(tmp_path)
    SQLiteSessionVWAPStore(path).save(_vwap_record())

    snapshot = read_local_snapshot(
        path, now=datetime(2026, 12, 12, 0, 1, 30, tzinfo=timezone.utc)
    )

    assert snapshot.session_vwap["status"] == "NOT_AVAILABLE"
    assert snapshot.session_vwap["freshness_status"] == "MISSING"
    assert snapshot.session_vwap["session_start"] == "2026-12-12T00:00:00.000000Z"
    assert snapshot.session_vwap["value"] is None
    assert snapshot.session_vwap["last_candle_close"] is None


def test_snapshot_keeps_market_visible_when_wallet_economic_integrity_is_invalid(tmp_path):
    path = _database(tmp_path)
    wallet = SQLitePaperStore(path)
    portfolio = wallet.create_portfolio("1000", idempotency_key="wallet-corrupt-market-01")
    SQLiteMarketDataStore(path).save_quote(_quote())
    with sqlite3.connect(path) as connection:
        connection.execute(
            """INSERT INTO paper_ledger_entries
            (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
            VALUES ('wallet-overdraft-0001', ?, 'WITHDRAWAL', '-1500', 'USDT', 'Corrupto', 'wallet-overdraft-0001')""",
            (portfolio.portfolio_id,),
        )
        connection.execute(
            """INSERT INTO paper_ledger_entries
            (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
            VALUES ('wallet-recovery-0001', ?, 'DEPOSIT', '1000', 'USDT', 'Compensación', 'wallet-recovery-0001')""",
            (portfolio.portfolio_id,),
        )

    snapshot = read_local_snapshot(path)

    assert snapshot.portfolio is not None
    assert snapshot.portfolio["ledger_balance"] is None
    assert snapshot.portfolio_integrity["economic"] == "UNRELIABLE"
    assert snapshot.portfolio_integrity["economic_issue"] == "NEGATIVE_INTERMEDIATE_BALANCE"
    assert snapshot.market_data["latest_quote"]["status"] == "FRESH"


def test_snapshot_marks_timestamp_regression_without_changing_economic_balance(tmp_path):
    path = _database(tmp_path)
    wallet = SQLitePaperStore(path)
    wallet.create_portfolio("1000", idempotency_key="wallet-temporal-01")
    wallet.post_cash_movement("DEPOSIT", "25", idempotency_key="wallet-temporal-02")
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER paper_ledger_no_update")
        connection.execute(
            "UPDATE paper_ledger_entries SET created_at='2099-01-01T00:00:00Z' WHERE entry_type='INITIAL_DEPOSIT'"
        )

    snapshot = read_local_snapshot(path)

    assert snapshot.portfolio["ledger_balance"] == "1025"
    assert snapshot.portfolio_integrity["economic"] == "VALID"
    assert snapshot.portfolio_integrity["temporal"] == "UNRELIABLE"
    assert snapshot.portfolio_integrity["temporal_issue"] == "TIMESTAMP_REGRESSION"
    assert snapshot.portfolio_integrity["daily_accounting_ready"] is False
