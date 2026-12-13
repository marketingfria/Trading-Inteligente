from decimal import Decimal
import sqlite3

import pytest

from trading_engine.domain_contracts import CancelPaperOrder, CreatePaperOrder
from trading_engine.local_order_store import (
    LocalOrderConflictError,
    LocalOrderInvariantError,
    LocalOrderNotFoundError,
    LocalOrderStateError,
    SQLitePaperOrderStore,
)
from trading_engine.local_store import SQLitePaperStore


def _setup(tmp_path):
    path = tmp_path / "paper.sqlite3"
    SQLitePaperStore(path).create_portfolio("1000")
    return path, SQLitePaperOrderStore(path)


def _request(key="paper-order-create-0001"):
    return CreatePaperOrder(
        symbol="BTCUSDT", side="LONG", trade_action="BUY", order_type="LIMIT",
        quantity=Decimal("0.001"), stop_price=Decimal("60000"),
        limit_price=Decimal("65000"), idempotency_key=key,
    )


def test_create_paper_order_persists_intent_without_execution_or_reservation(tmp_path):
    path, store = _setup(tmp_path)
    order = store.create(_request())

    assert order.status == "AWAITING_PRICE"
    assert order.version == 1
    assert order.decision == "CREATED"
    listed = store.list_orders()
    assert len(listed) == 1
    assert listed[0].order_id == order.order_id
    assert listed[0].status == order.status
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM paper_local_order_events").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='paper_fills'").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='paper_cash_reservations'").fetchone()[0] == 0


def test_order_and_lifecycle_survive_store_reopen(tmp_path):
    path, store = _setup(tmp_path)
    created = store.create(_request())
    reopened = SQLitePaperOrderStore(path)

    recovered = reopened.list_orders()[0]
    assert recovered.order_id == created.order_id
    assert recovered.quantity == Decimal("0.001")
    assert recovered.status == "AWAITING_PRICE"
    assert recovered.version == 1


def test_create_is_idempotent_and_rejects_different_payload(tmp_path):
    _path, store = _setup(tmp_path)
    first = store.create(_request())
    replay = store.create(_request())
    assert replay.order_id == first.order_id
    assert replay.decision == "ALREADY_CREATED"

    changed = CreatePaperOrder(
        symbol="BTCUSDT", side="LONG", trade_action="BUY", order_type="LIMIT",
        quantity=Decimal("0.002"), stop_price=Decimal("60000"),
        limit_price=Decimal("65000"), idempotency_key="paper-order-create-0001",
    )
    with pytest.raises(LocalOrderConflictError):
        store.create(changed)


def test_create_requires_initialized_local_paper_portfolio(tmp_path):
    store = SQLitePaperOrderStore(tmp_path / "empty.sqlite3")
    with pytest.raises(LocalOrderInvariantError):
        store.create(_request())


def test_sell_and_short_orders_remain_blocked(tmp_path):
    _path, store = _setup(tmp_path)
    invalid = CreatePaperOrder(
        symbol="BTCUSDT", side="SHORT", trade_action="SELL", order_type="MARKET",
        quantity=Decimal("0.001"), stop_price=Decimal("70000"),
        idempotency_key="paper-order-short-0001",
    )
    with pytest.raises(ValueError, match="BUY"):
        store.create(invalid)


def test_cancel_is_atomic_and_advances_lifecycle_once(tmp_path):
    _path, store = _setup(tmp_path)
    created = store.create(_request())
    cancelled = store.cancel(
        created.order_id, CancelPaperOrder(idempotency_key="paper-order-cancel-0001")
    )
    assert cancelled.status == "CANCELLED"
    assert cancelled.version == 2

    replay = store.cancel(
        created.order_id, CancelPaperOrder(idempotency_key="paper-order-cancel-0001")
    )
    assert replay.status == "CANCELLED"
    assert replay.version == 2
    assert replay.decision == "ALREADY_CANCELLED"


def test_cancel_rejects_reuse_of_key_for_another_order(tmp_path):
    _path, store = _setup(tmp_path)
    first = store.create(_request("paper-order-create-0001"))
    second = store.create(_request("paper-order-create-0002"))
    store.cancel(first.order_id, CancelPaperOrder(idempotency_key="paper-order-cancel-0001"))
    with pytest.raises(LocalOrderConflictError):
        store.cancel(second.order_id, CancelPaperOrder(idempotency_key="paper-order-cancel-0001"))


def test_cancel_rejects_unknown_order_and_terminal_order(tmp_path):
    _path, store = _setup(tmp_path)
    with pytest.raises(LocalOrderNotFoundError):
        store.cancel("00000000-0000-0000-0000-000000000000",
                     CancelPaperOrder(idempotency_key="paper-order-cancel-0001"))
    created = store.create(_request())
    store.cancel(created.order_id, CancelPaperOrder(idempotency_key="paper-order-cancel-0002"))
    with pytest.raises(LocalOrderStateError):
        store.cancel(created.order_id, CancelPaperOrder(idempotency_key="paper-order-cancel-0003"))


def test_order_events_are_append_only(tmp_path):
    path, store = _setup(tmp_path)
    created = store.create(_request())
    with sqlite3.connect(path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE paper_local_order_events SET action='CANCELLED'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM paper_local_order_events")
    assert store.list_orders()[0].order_id == created.order_id


def test_local_order_schema_v5_remains_in_shared_migration_history_v15(tmp_path):
    path, _store = _setup(tmp_path)
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 15
        assert connection.execute(
            "SELECT version, name FROM paper_schema_migrations WHERE version=5"
        ).fetchone() == (5, "persist_local_paper_order_intents_and_lifecycle")
        assert connection.execute(
            "SELECT version, name FROM paper_schema_migrations ORDER BY version"
        ).fetchall()[-1] == (15, "persist_coordinated_multitimeframe_capture_identity")



def test_order_create_and_cancel_never_change_cash_ledger_even_after_reopen(tmp_path):
    path, order_store = _setup(tmp_path)
    cash_store = SQLitePaperStore(path)
    initial_snapshot = cash_store.snapshot()
    initial_ledger = cash_store.ledger()

    created = order_store.create(_request())
    cancelled = order_store.cancel(
        created.order_id,
        CancelPaperOrder(idempotency_key="paper-order-cancel-0001"),
    )
    assert created.status == "AWAITING_PRICE"
    assert cancelled.status == "CANCELLED"

    # Reopen both stores to prove the separation is durable, not just in-memory.
    reopened_cash_store = SQLitePaperStore(path)
    reopened_order_store = SQLitePaperOrderStore(path)
    assert reopened_cash_store.snapshot() == initial_snapshot
    assert reopened_cash_store.ledger() == initial_ledger
    recovered = reopened_order_store.list_orders()
    assert len(recovered) == 1
    assert recovered[0].order_id == created.order_id
    assert recovered[0].status == "CANCELLED"
    assert recovered[0].version == 2


def test_create_order_is_blocked_when_cash_ledger_has_negative_intermediate_balance(tmp_path):
    path, store = _setup(tmp_path)
    cash = SQLitePaperStore(path)
    portfolio = cash.snapshot()
    with sqlite3.connect(path) as connection:
        portfolio_id = connection.execute(
            "SELECT portfolio_id FROM paper_portfolios"
        ).fetchone()[0]
        connection.execute(
            """INSERT INTO paper_ledger_entries
            (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
            VALUES ('order-ledger-overdraft-1', ?, 'WITHDRAWAL', '-1500', 'USDT', 'Corrupto', 'order-ledger-overdraft-1')""",
            (portfolio_id,),
        )
        connection.execute(
            """INSERT INTO paper_ledger_entries
            (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
            VALUES ('order-ledger-recover-1', ?, 'DEPOSIT', '1000', 'USDT', 'Compensación', 'order-ledger-recover-1')""",
            (portfolio_id,),
        )

    with pytest.raises(LocalOrderInvariantError, match="integridad económica"):
        store.create(_request("paper-order-corrupt-wallet-01"))

    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM paper_local_orders").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM paper_local_order_events").fetchone()[0] == 0
