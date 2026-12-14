from datetime import datetime
from decimal import Decimal
import sqlite3

import pytest

from trading_engine.android_database import LocalDatabaseError
from trading_engine.local_store import (
    LocalStoreConflictError,
    LocalStoreInsufficientFundsError,
    LocalStoreInvariantError,
    SQLitePaperStore,
    canonical_decimal,
)


def test_canonical_decimal_uses_exact_text_and_no_exponent():
    assert canonical_decimal(Decimal("1000.00000000")) == "1000"
    assert canonical_decimal("1.23000000") == "1.23"
    assert canonical_decimal("-0.00000000") == "0"


@pytest.mark.parametrize(
    "value",
    [1.25, True, False, float("nan"), "NaN", "Infinity", "1E+3", " 1", "1 ", "+1", "1,25", "１.２"],
)
def test_canonical_decimal_rejects_unsafe_values(value):
    with pytest.raises((TypeError, ValueError)):
        canonical_decimal(value)


@pytest.mark.parametrize(
    "value",
    [
        "1.000000001",
        "10000000000000000",
        "1234567890123456789012345",
    ],
)
def test_canonical_decimal_rejects_precision_outside_numeric_24_8(value):
    with pytest.raises(ValueError):
        canonical_decimal(value)


def test_create_portfolio_writes_initial_deposit_atomically(tmp_path):
    store = SQLitePaperStore(tmp_path / "paper.sqlite3")

    snapshot = store.create_portfolio("1000.25000000")

    assert snapshot.currency == "USDT"
    assert snapshot.ledger_balance == Decimal("1000.25")
    assert snapshot.ledger_entries == 1
    entries = store.ledger()
    assert len(entries) == 1
    assert entries[0].entry_type == "INITIAL_DEPOSIT"
    assert entries[0].amount == Decimal("1000.25")


def test_portfolio_and_ledger_survive_store_recreation(tmp_path):
    path = tmp_path / "paper.sqlite3"
    first = SQLitePaperStore(path)
    first.create_portfolio("1000")
    first.post_cash_movement(
        "DEPOSIT", "25.50", idempotency_key="deposit-0001", description="Aporte"
    )

    reopened = SQLitePaperStore(path)

    assert reopened.snapshot().ledger_balance == Decimal("1025.5")
    assert reopened.snapshot().ledger_entries == 2


def test_create_portfolio_is_idempotent_for_same_initial_balance(tmp_path):
    store = SQLitePaperStore(tmp_path / "paper.sqlite3")

    first = store.create_portfolio("1000")
    second = store.create_portfolio("1000")

    assert first.portfolio_id == second.portfolio_id
    assert second.ledger_entries == 1


def test_create_portfolio_rejects_conflicting_initial_balance(tmp_path):
    store = SQLitePaperStore(tmp_path / "paper.sqlite3")
    store.create_portfolio("1000")

    with pytest.raises(LocalStoreConflictError):
        store.create_portfolio("1001")


def test_deposit_and_withdrawal_are_signed_append_only_movements(tmp_path):
    store = SQLitePaperStore(tmp_path / "paper.sqlite3")
    store.create_portfolio("1000")

    deposit = store.post_cash_movement(
        "DEPOSIT", "50", idempotency_key="deposit-0001"
    )
    withdrawal = store.post_cash_movement(
        "WITHDRAWAL", "20.25", idempotency_key="withdraw-0001"
    )

    assert deposit.amount == Decimal("50")
    assert withdrawal.amount == Decimal("-20.25")
    assert store.snapshot().ledger_balance == Decimal("1029.75")
    assert store.snapshot().ledger_entries == 3


def test_same_idempotency_key_and_payload_returns_original_entry(tmp_path):
    store = SQLitePaperStore(tmp_path / "paper.sqlite3")
    store.create_portfolio("1000")

    first = store.post_cash_movement(
        "DEPOSIT", "50.00", idempotency_key="deposit-0001", description="Aporte"
    )
    second = store.post_cash_movement(
        "DEPOSIT", "50", idempotency_key="deposit-0001", description="Aporte"
    )

    assert first.entry_id == second.entry_id
    assert store.snapshot().ledger_entries == 2


def test_idempotency_key_reuse_with_different_payload_is_rejected(tmp_path):
    store = SQLitePaperStore(tmp_path / "paper.sqlite3")
    store.create_portfolio("1000")
    store.post_cash_movement("DEPOSIT", "50", idempotency_key="deposit-0001")

    with pytest.raises(LocalStoreConflictError):
        store.post_cash_movement("DEPOSIT", "51", idempotency_key="deposit-0001")


def test_withdrawal_cannot_make_cash_ledger_negative(tmp_path):
    store = SQLitePaperStore(tmp_path / "paper.sqlite3")
    store.create_portfolio("100")

    with pytest.raises(LocalStoreInsufficientFundsError):
        store.post_cash_movement(
            "WITHDRAWAL", "100.01", idempotency_key="withdraw-0001"
        )

    assert store.snapshot().ledger_balance == Decimal("100")
    assert store.snapshot().ledger_entries == 1


def test_ledger_rows_cannot_be_updated_or_deleted(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLitePaperStore(path)
    store.create_portfolio("100")

    with sqlite3.connect(path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE paper_ledger_entries SET amount='200'"
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM paper_ledger_entries")


def test_snapshot_rejects_noncanonical_persisted_decimal_text(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLitePaperStore(path)
    snapshot = store.create_portfolio("100")

    with sqlite3.connect(path) as connection:
        connection.execute(
            """
            INSERT INTO paper_ledger_entries
                (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
            VALUES (?, ?, 'DEPOSIT', ?, 'USDT', ?, ?)
            """,
            ("tampered-entry-0001", snapshot.portfolio_id, "1E+3", "Registro alterado", "tampered-0001"),
        )

    with pytest.raises(LocalStoreInvariantError, match="decimal"):
        store.snapshot()


def test_snapshot_requires_an_initialized_portfolio(tmp_path):
    store = SQLitePaperStore(tmp_path / "paper.sqlite3")

    with pytest.raises(LocalStoreInvariantError):
        store.snapshot()


def test_database_constraints_reject_invalid_ledger_signs(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLitePaperStore(path)
    portfolio = store.create_portfolio("100")

    with sqlite3.connect(path) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """INSERT INTO paper_ledger_entries
                (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
                VALUES ('bad-deposit-0001', ?, 'DEPOSIT', '-5', 'USDT', 'invalid', 'bad-deposit-0001')""",
                (portfolio.portfolio_id,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """INSERT INTO paper_ledger_entries
                (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
                VALUES ('bad-withdraw-001', ?, 'WITHDRAWAL', '5', 'USDT', 'invalid', 'bad-withdraw-001')""",
                (portfolio.portfolio_id,),
            )


def test_local_store_uses_shared_versioned_migration_history(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLitePaperStore(path)
    store.create_portfolio("100")

    with sqlite3.connect(path) as connection:
        versions = connection.execute(
            "SELECT version FROM paper_schema_migrations ORDER BY version"
        ).fetchall()
        assert versions == [(1,), (2,), (3,), (4,), (5,), (6,), (7,), (8,), (9,), (10,), (11,), (12,), (13,), (14,), (15,), (16,)]
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 16
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone() is None


def test_recovery_rejects_ledger_rows_with_sign_inconsistent_with_type(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLitePaperStore(path)
    portfolio = store.create_portfolio("100")

    with sqlite3.connect(path) as raw_connection:
        raw_connection.execute("PRAGMA ignore_check_constraints = ON")
        raw_connection.execute(
            """
            INSERT INTO paper_ledger_entries
                (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
            VALUES ('corrupt-deposit-0001', ?, 'DEPOSIT', '-5', 'USDT', 'Corrupto', 'corrupt-deposit-0001')
            """,
            (portfolio.portfolio_id,),
        )

    # SQLite quick_check detects the violated CHECK during normal reopening.
    with pytest.raises(LocalDatabaseError, match="quick_check"):
        SQLitePaperStore(path)

    # Exercise the economic audit directly as well: even when a connection is
    # already open, the domain audit must reject the semantically invalid row.
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        with pytest.raises(LocalStoreInvariantError, match="depósito"):
            store._audit_portfolio_ledger(connection, portfolio.portfolio_id)
    finally:
        connection.close()


def test_recovery_rejects_portfolio_without_initial_deposit(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLitePaperStore(path)
    store.create_portfolio("100")

    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER paper_ledger_no_delete")
        connection.execute(
            "DELETE FROM paper_ledger_entries WHERE entry_type='INITIAL_DEPOSIT'"
        )

    with pytest.raises(LocalStoreInvariantError, match="depósito inicial"):
        SQLitePaperStore(path)


def test_recovery_rejects_movements_before_initial_deposit(tmp_path):
    path = tmp_path / "paper.sqlite3"
    SQLitePaperStore(path)

    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT INTO paper_portfolios (portfolio_id, currency) VALUES ('portfolio-order-0001', 'USDT')"
        )
        connection.execute(
            """
            INSERT INTO paper_ledger_entries
                (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
            VALUES ('deposit-before-initial', 'portfolio-order-0001', 'DEPOSIT', '5', 'USDT', 'Aporte', 'deposit-before-0001')
            """
        )
        connection.execute(
            """
            INSERT INTO paper_ledger_entries
                (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
            VALUES ('initial-after-deposit', 'portfolio-order-0001', 'INITIAL_DEPOSIT', '100', 'USDT', 'Saldo inicial', 'initial-after-0001')
            """
        )

    with pytest.raises(LocalStoreInvariantError, match="primer movimiento"):
        SQLitePaperStore(path)


def test_public_store_operations_close_each_sqlite_connection(tmp_path, monkeypatch):
    store = SQLitePaperStore(tmp_path / "paper.sqlite3")
    opened = []
    original_connect = store._connect

    def tracked_connect():
        connection = original_connect()
        opened.append(connection)
        return connection

    monkeypatch.setattr(store, "_connect", tracked_connect)

    store.create_portfolio("100")
    store.post_cash_movement("DEPOSIT", "5", idempotency_key="deposit-close-01")
    store.snapshot()
    store.ledger()

    assert len(opened) == 4
    for connection in opened:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")


@pytest.mark.parametrize(
    ("movement_type", "amount", "key"),
    [
        ("DEPOSIT", "25", "atomic-deposit-01"),
        ("WITHDRAWAL", "25", "atomic-withdraw-01"),
    ],
)
def test_cash_movement_insert_failure_is_atomic(tmp_path, movement_type, amount, key):
    path = tmp_path / "paper.sqlite3"
    store = SQLitePaperStore(path)
    store.create_portfolio("100")

    trigger_name = f"reject_{movement_type.lower()}"
    with sqlite3.connect(path) as connection:
        connection.execute(
            f"""
            CREATE TRIGGER {trigger_name}
            BEFORE INSERT ON paper_ledger_entries
            WHEN NEW.entry_type = '{movement_type}'
            BEGIN
                SELECT RAISE(ABORT, 'injected ledger write failure');
            END
            """
        )

    with pytest.raises(sqlite3.IntegrityError, match="injected ledger write failure"):
        store.post_cash_movement(movement_type, amount, idempotency_key=key)

    snapshot = store.snapshot()
    assert snapshot.ledger_balance == Decimal("100")
    assert snapshot.ledger_entries == 1
    assert len(store.ledger()) == 1


def test_concurrent_idempotent_deposit_creates_one_ledger_entry(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "paper.sqlite3"
    SQLitePaperStore(path).create_portfolio("100")
    barrier = Barrier(2)

    def post_same_deposit():
        store = SQLitePaperStore(path)
        barrier.wait(timeout=5)
        return store.post_cash_movement(
            "DEPOSIT", "7.5", idempotency_key="concurrent-deposit-01"
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = list(executor.map(lambda _: post_same_deposit(), range(2)))

    assert first.entry_id == second.entry_id
    snapshot = SQLitePaperStore(path).snapshot()
    assert snapshot.ledger_balance == Decimal("107.5")
    assert snapshot.ledger_entries == 2


def test_concurrent_withdrawals_cannot_overdraw_paper_cash(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "paper.sqlite3"
    SQLitePaperStore(path).create_portfolio("100")
    stores = [SQLitePaperStore(path), SQLitePaperStore(path)]
    barrier = Barrier(2)

    def withdraw(store, key):
        barrier.wait(timeout=5)
        try:
            store.post_cash_movement(
                "WITHDRAWAL", "70", idempotency_key=key
            )
            return "accepted"
        except LocalStoreInsufficientFundsError:
            return "rejected"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(
            lambda item: withdraw(*item),
            [(stores[0], "concurrent-withdraw-01"),
             (stores[1], "concurrent-withdraw-02")],
        ))

    assert sorted(results) == ["accepted", "rejected"]
    snapshot = SQLitePaperStore(path).snapshot()
    assert snapshot.ledger_balance == Decimal("30")
    assert snapshot.ledger_entries == 2

def test_create_portfolio_rolls_back_if_initial_ledger_insert_fails(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLitePaperStore(path)

    with sqlite3.connect(path) as connection:
        connection.execute(
            """
            CREATE TRIGGER reject_initial_deposit
            BEFORE INSERT ON paper_ledger_entries
            WHEN NEW.entry_type = 'INITIAL_DEPOSIT'
            BEGIN
                SELECT RAISE(ABORT, 'injected initial ledger failure');
            END
            """
        )

    with pytest.raises(sqlite3.IntegrityError, match="injected initial ledger failure"):
        store.create_portfolio("100")

    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM paper_portfolios").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM paper_ledger_entries").fetchone()[0] == 0


def test_new_ledger_movements_store_utc_microsecond_timestamps(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLitePaperStore(path)
    store.create_portfolio("100")
    store.post_cash_movement("DEPOSIT", "5", idempotency_key="timestamp-deposit-01")

    with sqlite3.connect(path) as connection:
        timestamps = [
            row[0] for row in connection.execute(
                "SELECT created_at FROM paper_ledger_entries ORDER BY rowid"
            ).fetchall()
        ]

    assert len(timestamps) == 2
    for value in timestamps:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        assert parsed.tzinfo is not None
        assert parsed.utcoffset().total_seconds() == 0
        assert value.endswith("Z")
        assert len(value.split(".")[-1].removesuffix("Z")) == 6


def test_economic_audit_rejects_negative_intermediate_balance_even_if_final_positive(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLitePaperStore(path)
    portfolio = store.create_portfolio("100")

    with sqlite3.connect(path) as connection:
        connection.execute(
            """INSERT INTO paper_ledger_entries
            (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
            VALUES ('withdrawal-overdraft-01', ?, 'WITHDRAWAL', '-150', 'USDT', 'Corrupto', 'withdrawal-overdraft-01')""",
            (portfolio.portfolio_id,),
        )
        connection.execute(
            """INSERT INTO paper_ledger_entries
            (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
            VALUES ('deposit-recovery-0001', ?, 'DEPOSIT', '100', 'USDT', 'Compensación', 'deposit-recovery-0001')""",
            (portfolio.portfolio_id,),
        )

    with pytest.raises(LocalStoreInvariantError, match="saldo negativo intermedio"):
        store.snapshot()


def test_cash_movement_remains_available_when_only_ledger_timestamps_are_unreliable(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLitePaperStore(path)
    store.create_portfolio("100")
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER paper_ledger_no_update")
        connection.execute(
            "UPDATE paper_ledger_entries SET created_at='2099-01-01T00:00:00Z' WHERE entry_type='INITIAL_DEPOSIT'"
        )

    deposit = store.post_cash_movement(
        "DEPOSIT", "10", idempotency_key="temporal-bad-deposit-01"
    )

    assert deposit.amount == Decimal("10")
    assert store.snapshot().ledger_balance == Decimal("110")


def test_create_portfolio_audits_existing_ledger_before_reporting_balance_conflict(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLitePaperStore(path)
    portfolio = store.create_portfolio("100")
    with sqlite3.connect(path) as connection:
        connection.execute(
            """INSERT INTO paper_ledger_entries
            (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
            VALUES ('bad-withdrawal-order-1', ?, 'WITHDRAWAL', '-150', 'USDT', 'Corrupto', 'bad-withdrawal-order-1')""",
            (portfolio.portfolio_id,),
        )
        connection.execute(
            """INSERT INTO paper_ledger_entries
            (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
            VALUES ('recovery-deposit-0001', ?, 'DEPOSIT', '100', 'USDT', 'Compensación', 'recovery-deposit-0001')""",
            (portfolio.portfolio_id,),
        )

    with pytest.raises(LocalStoreInvariantError, match="saldo negativo intermedio"):
        store.create_portfolio("101")
