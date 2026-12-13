"""Local, platform-neutral SQLite persistence for the Android PAPER wallet.

This module implements portfolio and append-only cash-ledger primitives. Local
order intents and their lifecycle are managed separately by local_order_store;
this module does not implement cash reservations, fills, or positions. Economic
values are stored as canonical decimal TEXT, never SQLite REAL.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
import re
import sqlite3
from typing import Literal
from uuid import uuid4

from trading_engine.android_database import connect_local_database
from trading_engine.ledger_integrity import canonical_decimal, validate_ledger_rows

_SCHEMA_VERSION = 1
_MAX_BALANCE = Decimal("1000000000")
_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


class LocalStoreError(RuntimeError):
    """Base class for local persistence failures."""


class LocalStoreInvariantError(LocalStoreError):
    """Raised when persisted data violates an economic invariant."""


class LocalStoreConflictError(LocalStoreError):
    """Raised when an idempotency key is reused for different content."""


class LocalStoreInsufficientFundsError(LocalStoreError):
    """Raised when a withdrawal would make the cash ledger negative."""


@dataclass(frozen=True, slots=True)
class LocalPortfolioSnapshot:
    portfolio_id: str
    currency: Literal["USDT"]
    ledger_balance: Decimal
    ledger_entries: int


@dataclass(frozen=True, slots=True)
class LocalLedgerEntry:
    entry_id: str
    entry_type: Literal["INITIAL_DEPOSIT", "DEPOSIT", "WITHDRAWAL"]
    amount: Decimal
    currency: Literal["USDT"]
    description: str
    idempotency_key: str


def _decimal_from_storage(value: object) -> Decimal:
    """Load only canonical decimal TEXT; never repair corrupted ledger data."""
    if not isinstance(value, str):
        raise LocalStoreInvariantError("El ledger contiene un importe que no es TEXT.")
    try:
        canonical = canonical_decimal(value)
    except (TypeError, ValueError) as exc:
        raise LocalStoreInvariantError("El ledger contiene un importe decimal inválido.") from exc
    if canonical != value:
        raise LocalStoreInvariantError("El ledger contiene un importe decimal no canónico.")
    return Decimal(value)


def _validate_key(value: str) -> None:
    if not isinstance(value, str) or _KEY_PATTERN.fullmatch(value) is None:
        raise ValueError("idempotency_key debe tener entre 8 y 128 caracteres permitidos.")


def _validate_description(value: str) -> None:
    if not isinstance(value, str) or not 1 <= len(value) <= 240:
        raise ValueError("description debe contener entre 1 y 240 caracteres.")


class SQLitePaperStore:
    """SQLite store with atomic initial funding and append-only cash ledger."""

    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)
        if self.database_path != ":memory:":
            path = Path(self.database_path).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            self.database_path = str(path)
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        return connect_local_database(self.database_path, timeout_seconds=15.0)

    @contextmanager
    def _connection(self):
        connection = self._connect()
        try:
            yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        # Economic tables are created by the same checksummed migration chain
        # as metadata; opening the store never creates a parallel schema history.
        with self._connection() as connection:
            portfolio = connection.execute(
                "SELECT portfolio_id FROM paper_portfolios LIMIT 1"
            ).fetchone()
            if portfolio is not None:
                self._audit_portfolio_ledger(connection, portfolio["portfolio_id"])

    def create_portfolio(
        self,
        initial_balance: Decimal | str = "1000.00",
        *,
        idempotency_key: str = "initial-wallet-0001",
    ) -> LocalPortfolioSnapshot:
        amount_text = canonical_decimal(initial_balance)
        amount = Decimal(amount_text)
        if amount <= 0 or amount > _MAX_BALANCE:
            raise ValueError("initial_balance debe ser mayor que cero y no superar 1000000000.")
        _validate_key(idempotency_key)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                existing = connection.execute(
                    "SELECT portfolio_id FROM paper_portfolios ORDER BY created_at LIMIT 1"
                ).fetchone()
                if existing:
                    self._audit_portfolio_ledger(connection, existing["portfolio_id"])
                    entry = connection.execute(
                        "SELECT amount, entry_type FROM paper_ledger_entries WHERE portfolio_id=? "
                        "AND entry_type='INITIAL_DEPOSIT'",
                        (existing["portfolio_id"],),
                    ).fetchone()
                    if entry is None or entry["amount"] != amount_text:
                        raise LocalStoreConflictError(
                            "La cartera ya existe con un saldo inicial diferente."
                        )
                    connection.commit()
                    return self._snapshot_from_connection(connection, existing["portfolio_id"])
                portfolio_id = str(uuid4())
                connection.execute(
                    "INSERT INTO paper_portfolios(portfolio_id, currency) VALUES (?, 'USDT')",
                    (portfolio_id,),
                )
                connection.execute(
                    """
                    INSERT INTO paper_ledger_entries
                    (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key, created_at)
                    VALUES (?, ?, 'INITIAL_DEPOSIT', ?, 'USDT', ?, ?, ?)
                    """,
                    (str(uuid4()), portfolio_id, amount_text, "Saldo inicial PAPER", idempotency_key, _utc_timestamp()),
                )
                connection.commit()
                return self._snapshot_from_connection(connection, portfolio_id)
            except Exception:
                connection.rollback()
                raise

    def post_cash_movement(
        self,
        movement_type: Literal["DEPOSIT", "WITHDRAWAL"],
        amount: Decimal | str,
        *,
        idempotency_key: str,
        description: str = "Movimiento de cartera PAPER",
    ) -> LocalLedgerEntry:
        if movement_type not in ("DEPOSIT", "WITHDRAWAL"):
            raise ValueError("movement_type debe ser DEPOSIT o WITHDRAWAL.")
        amount_text = canonical_decimal(amount)
        magnitude = Decimal(amount_text)
        if magnitude <= 0 or magnitude > _MAX_BALANCE:
            raise ValueError("amount debe ser mayor que cero y no superar 1000000000.")
        _validate_key(idempotency_key)
        _validate_description(description)
        signed = magnitude if movement_type == "DEPOSIT" else -magnitude
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                portfolio = connection.execute(
                    "SELECT portfolio_id FROM paper_portfolios ORDER BY created_at LIMIT 1"
                ).fetchone()
                if portfolio is None:
                    raise LocalStoreInvariantError("No existe una cartera PAPER inicializada.")
                # Audit the complete ledger before even returning an idempotent replay.
                # A retry must never mask unrelated persisted corruption.
                current = self._balance_from_connection(connection, portfolio["portfolio_id"])
                existing = connection.execute(
                    "SELECT * FROM paper_ledger_entries WHERE idempotency_key=?",
                    (idempotency_key,),
                ).fetchone()
                if existing is not None:
                    if (
                        existing["portfolio_id"] != portfolio["portfolio_id"]
                        or existing["entry_type"] != movement_type
                        or existing["amount"] != canonical_decimal(signed)
                        or existing["description"] != description
                    ):
                        raise LocalStoreConflictError(
                            "La clave idempotente ya se utilizó con otro movimiento."
                        )
                    connection.commit()
                    return self._entry_from_row(existing)
                if current + signed < 0:
                    raise LocalStoreInsufficientFundsError(
                        "El retiro dejaría el saldo PAPER negativo."
                    )
                entry_id = str(uuid4())
                connection.execute(
                    """
                    INSERT INTO paper_ledger_entries
                    (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key, created_at)
                    VALUES (?, ?, ?, ?, 'USDT', ?, ?, ?)
                    """,
                    (
                        entry_id,
                        portfolio["portfolio_id"],
                        movement_type,
                        canonical_decimal(signed),
                        description,
                        idempotency_key,
                        _utc_timestamp(),
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM paper_ledger_entries WHERE entry_id=?", (entry_id,)
                ).fetchone()
                connection.commit()
                return self._entry_from_row(row)
            except Exception:
                connection.rollback()
                raise

    def snapshot(self) -> LocalPortfolioSnapshot:
        with self._connection() as connection:
            portfolio = connection.execute(
                "SELECT portfolio_id FROM paper_portfolios ORDER BY created_at LIMIT 1"
            ).fetchone()
            if portfolio is None:
                raise LocalStoreInvariantError("No existe una cartera PAPER inicializada.")
            return self._snapshot_from_connection(connection, portfolio["portfolio_id"])

    def ledger(self) -> tuple[LocalLedgerEntry, ...]:
        with self._connection() as connection:
            portfolio = connection.execute(
                "SELECT portfolio_id FROM paper_portfolios LIMIT 1"
            ).fetchone()
            if portfolio is None:
                raise LocalStoreInvariantError("No existe una cartera PAPER inicializada.")
            self._audit_portfolio_ledger(connection, portfolio["portfolio_id"])
            rows = connection.execute(
                "SELECT * FROM paper_ledger_entries ORDER BY rowid"
            ).fetchall()
            return tuple(self._entry_from_row(row) for row in rows)

    @staticmethod
    def _audit_portfolio_ledger(
        connection: sqlite3.Connection, portfolio_id: str
    ) -> Decimal:
        portfolios = connection.execute(
            "SELECT COUNT(*) AS count FROM paper_portfolios"
        ).fetchone()["count"]
        if portfolios != 1:
            raise LocalStoreInvariantError(
                "El almacén debe contener exactamente una cartera PAPER."
            )

        rows = connection.execute(
            """
            SELECT rowid, entry_type, amount, currency, created_at
            FROM paper_ledger_entries
            WHERE portfolio_id=?
            ORDER BY rowid
            """,
            (portfolio_id,),
        ).fetchall()
        result = validate_ledger_rows(
            tuple(dict(row) for row in rows),
            portfolio_currency="USDT",
        )
        if result.economic_status != "VALID" or result.balance is None:
            messages = {
                "LEDGER_EMPTY": "La cartera PAPER no tiene depósito inicial.",
                "INITIAL_DEPOSIT_NOT_FIRST": "El depósito inicial debe ser el primer movimiento del ledger.",
                "INITIAL_DEPOSIT_COUNT_INVALID": "La cartera debe tener exactamente un depósito inicial.",
                "UNSUPPORTED_PORTFOLIO_CURRENCY": "La cartera tiene una moneda no admitida.",
                "CURRENCY_MISMATCH": "El ledger contiene una moneda no admitida.",
                "AMOUNT_INVALID_OR_NONCANONICAL": "El ledger contiene un importe decimal inválido o no canónico.",
                "ENTRY_SIGN_INVALID": "El depósito o retiro tiene un signo incompatible con su tipo.",
                "ENTRY_TYPE_INVALID": "El ledger contiene un tipo de movimiento desconocido.",
                "NEGATIVE_INTERMEDIATE_BALANCE": "El ledger PAPER contiene saldo negativo intermedio.",
            }
            issue = result.economic_issue or "UNKNOWN"
            raise LocalStoreInvariantError(
                messages.get(issue, f"El ledger PAPER no supera la integridad económica: {issue}.")
            )
        # A damaged timestamp never changes the economic balance or blocks a
        # deposit/withdrawal. Historical calculations must inspect chronology.
        return result.balance

    @classmethod
    def _balance_from_connection(cls, connection: sqlite3.Connection, portfolio_id: str) -> Decimal:
        return cls._audit_portfolio_ledger(connection, portfolio_id)

    @classmethod
    def _snapshot_from_connection(
        cls, connection: sqlite3.Connection, portfolio_id: str
    ) -> LocalPortfolioSnapshot:
        balance = cls._balance_from_connection(connection, portfolio_id)
        count = connection.execute(
            "SELECT COUNT(*) AS count FROM paper_ledger_entries WHERE portfolio_id=?",
            (portfolio_id,),
        ).fetchone()["count"]
        if balance < 0:
            raise LocalStoreInvariantError("El ledger PAPER contiene saldo negativo.")
        return LocalPortfolioSnapshot(
            portfolio_id=portfolio_id,
            currency="USDT",
            ledger_balance=balance,
            ledger_entries=count,
        )

    @staticmethod
    def _entry_from_row(row: sqlite3.Row) -> LocalLedgerEntry:
        return LocalLedgerEntry(
            entry_id=row["entry_id"],
            entry_type=row["entry_type"],
            amount=_decimal_from_storage(row["amount"]),
            currency="USDT",
            description=row["description"],
            idempotency_key=row["idempotency_key"],
        )
