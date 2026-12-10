"""Local, platform-neutral SQLite persistence for the Android PAPER wallet.

This first slice deliberately implements only portfolio and cash-ledger
primitives. It does not create orders, reservations, fills or positions.
All economic values are stored as canonical decimal TEXT, never SQLite REAL.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
import sqlite3
from typing import Literal
from uuid import uuid4

_SCHEMA_VERSION = 1
_MAX_DIGITS = 24
_MAX_SCALE = 8
_MAX_BALANCE = Decimal("1000000000")
_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
_DECIMAL_TEXT_PATTERN = re.compile(r"^-?[0-9]+(?:\.[0-9]+)?$")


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


def canonical_decimal(value: Decimal | str) -> str:
    """Validate and serialize an exact decimal without exponent notation."""
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError("Los importes deben recibirse como Decimal o texto, nunca float/bool.")
    if isinstance(value, str):
        # Locale-independent input: reject whitespace, plus signs, exponents,
        # comma separators, and Unicode lookalikes before Decimal parsing.
        if _DECIMAL_TEXT_PATTERN.fullmatch(value) is None:
            raise ValueError("El importe debe usar decimal canónico con dígitos ASCII y punto.")
        try:
            number = Decimal(value)
        except InvalidOperation as exc:
            raise ValueError("Importe decimal no válido.") from exc
    elif isinstance(value, Decimal):
        number = value
    else:
        raise TypeError("Los importes deben recibirse como Decimal o texto.")
    if not number.is_finite():
        raise ValueError("El importe debe ser finito.")
    if max(0, -number.as_tuple().exponent) > _MAX_SCALE:
        raise ValueError("El importe admite como máximo 8 decimales.")
    integer_digits = max(0, number.adjusted() + 1) if number else 0
    if len(number.as_tuple().digits) > _MAX_DIGITS or integer_digits > 16:
        raise ValueError("El importe supera la precisión Numeric(24,8): 16 enteros y 8 decimales.")
    # format(..., 'f') avoids exponent notation. Strip insignificant trailing
    # zeroes so numerically equal values have one stable idempotency form.
    rendered = format(number, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    if rendered in ("", "-0", "+0"):
        return "0"
    return rendered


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
        connection = sqlite3.connect(self.database_path, timeout=15, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        if self.database_path != ":memory:":
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = FULL")
        return connection

    @contextmanager
    def _connection(self):
        connection = self._connect()
        try:
            yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        with self._connection() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations "
                "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )
            applied = {
                row["version"]
                for row in connection.execute("SELECT version FROM schema_migrations")
            }
            if 1 not in applied:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    connection.execute(
                        """CREATE TABLE IF NOT EXISTS paper_portfolios (
                            portfolio_id TEXT PRIMARY KEY,
                            currency TEXT NOT NULL CHECK (currency = 'USDT'),
                            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                        )"""
                    )
                    connection.execute(
                        """CREATE TABLE IF NOT EXISTS paper_ledger_entries (
                            entry_id TEXT PRIMARY KEY,
                            portfolio_id TEXT NOT NULL REFERENCES paper_portfolios(portfolio_id),
                            entry_type TEXT NOT NULL CHECK (
                                entry_type IN ('INITIAL_DEPOSIT', 'DEPOSIT', 'WITHDRAWAL')
                            ),
                            amount TEXT NOT NULL,
                            currency TEXT NOT NULL CHECK (currency = 'USDT'),
                            description TEXT NOT NULL,
                            idempotency_key TEXT NOT NULL UNIQUE,
                            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                        )"""
                    )
                    connection.execute(
                        """CREATE UNIQUE INDEX IF NOT EXISTS one_initial_deposit_per_portfolio
                        ON paper_ledger_entries(portfolio_id)
                        WHERE entry_type = 'INITIAL_DEPOSIT'"""
                    )
                    connection.execute(
                        """CREATE TRIGGER IF NOT EXISTS paper_ledger_no_update
                        BEFORE UPDATE ON paper_ledger_entries
                        BEGIN
                            SELECT RAISE(ABORT, 'paper ledger is append-only');
                        END"""
                    )
                    connection.execute(
                        """CREATE TRIGGER IF NOT EXISTS paper_ledger_no_delete
                        BEFORE DELETE ON paper_ledger_entries
                        BEGIN
                            SELECT RAISE(ABORT, 'paper ledger is append-only');
                        END"""
                    )
                    connection.execute(
                        "INSERT INTO schema_migrations(version) VALUES (?)", (1,)
                    )
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise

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
                    (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
                    VALUES (?, ?, 'INITIAL_DEPOSIT', ?, 'USDT', ?, ?)
                    """,
                    (str(uuid4()), portfolio_id, amount_text, "Saldo inicial PAPER", idempotency_key),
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
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                portfolio = connection.execute(
                    "SELECT portfolio_id FROM paper_portfolios ORDER BY created_at LIMIT 1"
                ).fetchone()
                if portfolio is None:
                    raise LocalStoreInvariantError("No existe una cartera PAPER inicializada.")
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
                current = self._balance_from_connection(connection, portfolio["portfolio_id"])
                if current + signed < 0:
                    raise LocalStoreInsufficientFundsError(
                        "El retiro dejaría el saldo PAPER negativo."
                    )
                entry_id = str(uuid4())
                connection.execute(
                    """
                    INSERT INTO paper_ledger_entries
                    (entry_id, portfolio_id, entry_type, amount, currency, description, idempotency_key)
                    VALUES (?, ?, ?, ?, 'USDT', ?, ?)
                    """,
                    (
                        entry_id,
                        portfolio["portfolio_id"],
                        movement_type,
                        canonical_decimal(signed),
                        description,
                        idempotency_key,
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
        with self._connect() as connection:
            portfolio = connection.execute(
                "SELECT portfolio_id FROM paper_portfolios ORDER BY created_at LIMIT 1"
            ).fetchone()
            if portfolio is None:
                raise LocalStoreInvariantError("No existe una cartera PAPER inicializada.")
            return self._snapshot_from_connection(connection, portfolio["portfolio_id"])

    def ledger(self) -> tuple[LocalLedgerEntry, ...]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM paper_ledger_entries ORDER BY created_at, rowid"
            ).fetchall()
            return tuple(self._entry_from_row(row) for row in rows)

    @staticmethod
    def _balance_from_connection(connection: sqlite3.Connection, portfolio_id: str) -> Decimal:
        rows = connection.execute(
            "SELECT amount FROM paper_ledger_entries WHERE portfolio_id=?",
            (portfolio_id,),
        ).fetchall()
        return sum((_decimal_from_storage(row["amount"]) for row in rows), Decimal("0"))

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
