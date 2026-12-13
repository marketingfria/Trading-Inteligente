"""Transactional local persistence for safe PAPER order intents.

This slice stores BUY/LONG intents and their lifecycle only. It does not
reserve cash, evaluate risk, create fills/positions, or execute orders.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from trading_engine.android_database import connect_local_database
from trading_engine.domain_contracts import CancelPaperOrder, CreatePaperOrder
from trading_engine.local_store import LocalStoreInvariantError, SQLitePaperStore, canonical_decimal


class LocalOrderError(RuntimeError):
    """Base error for local PAPER order persistence."""


class LocalOrderNotFoundError(LocalOrderError):
    pass


class LocalOrderConflictError(LocalOrderError):
    pass


class LocalOrderStateError(LocalOrderError):
    pass


class LocalOrderInvariantError(LocalOrderError):
    pass


@dataclass(frozen=True, slots=True)
class LocalPaperOrder:
    order_id: str
    symbol: str
    side: str
    trade_action: str
    order_type: str
    quantity: Decimal
    stop_price: Decimal
    limit_price: Decimal | None
    status: str
    version: int
    created_at: str
    decision: str


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _request_payload(request: CreatePaperOrder) -> dict[str, str | None]:
    return {
        "symbol": request.symbol,
        "side": request.side,
        "trade_action": request.trade_action,
        "order_type": request.order_type,
        "quantity": canonical_decimal(request.quantity),
        "stop_price": canonical_decimal(request.stop_price),
        "limit_price": (
            canonical_decimal(request.limit_price) if request.limit_price is not None else None
        ),
    }


class SQLitePaperOrderStore:
    """Store local order intents with atomic lifecycle and append-only events."""

    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)
        if self.database_path != ":memory:":
            path = Path(self.database_path).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
            self.database_path = str(path)
        # Opening the shared database applies and verifies its migration chain.
        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        connection.close()

    def _connect(self) -> sqlite3.Connection:
        return connect_local_database(self.database_path, timeout_seconds=15.0)

    def create(self, request: CreatePaperOrder) -> LocalPaperOrder:
        if request.trade_action != "BUY" or request.side != "LONG":
            raise ValueError("En esta fase Spot solo se admiten órdenes BUY + LONG.")
        payload = _request_payload(request)
        payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        now = _now()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            portfolio = connection.execute(
                "SELECT portfolio_id FROM paper_portfolios ORDER BY created_at LIMIT 1"
            ).fetchone()
            if portfolio is None:
                raise LocalOrderInvariantError("Primero debe crearse una cartera virtual PAPER.")

            try:
                SQLitePaperStore._audit_portfolio_ledger(
                    connection, portfolio["portfolio_id"]
                )
            except LocalStoreInvariantError as exc:
                raise LocalOrderInvariantError(
                    "La cartera PAPER no supera la integridad económica; no se puede crear una nueva orden."
                ) from exc

            existing = connection.execute(
                "SELECT * FROM paper_local_orders WHERE idempotency_key=?",
                (request.idempotency_key,),
            ).fetchone()
            prior_event = connection.execute(
                "SELECT * FROM paper_local_order_events WHERE idempotency_key=?",
                (request.idempotency_key,),
            ).fetchone()
            if existing is not None:
                if prior_event is None or prior_event["action"] != "CREATED":
                    raise LocalOrderConflictError("La clave idempotente ya se utilizó.")
                if json.loads(prior_event["payload"]).get("request") != payload:
                    raise LocalOrderConflictError("La clave idempotente se reutilizó con otra orden.")
                result = self._load(connection, existing["order_id"], "ALREADY_CREATED")
                connection.commit()
                return result
            if prior_event is not None:
                raise LocalOrderConflictError("La clave idempotente ya se utilizó en otro evento.")

            order_id = str(uuid4())
            connection.execute(
                """INSERT INTO paper_local_orders
                (order_id, portfolio_id, symbol, side, trade_action, order_type,
                 quantity, stop_price, limit_price, idempotency_key, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    order_id, portfolio["portfolio_id"], request.symbol, request.side,
                    request.trade_action, request.order_type, payload["quantity"],
                    payload["stop_price"], payload["limit_price"], request.idempotency_key, now,
                ),
            )
            connection.execute(
                """INSERT INTO paper_local_order_lifecycle
                (order_id, status, version, updated_at) VALUES (?, 'AWAITING_PRICE', 1, ?)""",
                (order_id, now),
            )
            connection.execute(
                """INSERT INTO paper_local_order_events
                (event_id, order_id, action, idempotency_key, payload, created_at)
                VALUES (?, ?, 'CREATED', ?, ?, ?)""",
                (str(uuid4()), order_id, request.idempotency_key,
                 json.dumps({"request": payload, "execution_authorized": False},
                            sort_keys=True, separators=(",", ":")), now),
            )
            result = self._load(connection, order_id, "CREATED")
            connection.commit()
            return result
        except sqlite3.IntegrityError as exc:
            connection.rollback()
            raise LocalOrderConflictError("Conflicto de integridad al crear la orden PAPER.") from exc
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def cancel(self, order_id: str, request: CancelPaperOrder) -> LocalPaperOrder:
        now = _now()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            order = connection.execute(
                "SELECT order_id FROM paper_local_orders WHERE order_id=?", (order_id,)
            ).fetchone()
            if order is None:
                raise LocalOrderNotFoundError("No existe la orden PAPER solicitada.")
            lifecycle = connection.execute(
                "SELECT status, version FROM paper_local_order_lifecycle WHERE order_id=?",
                (order_id,),
            ).fetchone()
            if lifecycle is None:
                raise LocalOrderInvariantError("La orden no tiene ciclo de vida persistido.")

            prior = connection.execute(
                "SELECT order_id, action FROM paper_local_order_events WHERE idempotency_key=?",
                (request.idempotency_key,),
            ).fetchone()
            if prior is not None:
                if prior["order_id"] != order_id or prior["action"] != "CANCELLED":
                    raise LocalOrderConflictError("La clave de cancelación ya se utilizó.")
                result = self._load(connection, order_id, "ALREADY_CANCELLED")
                connection.commit()
                return result
            if lifecycle["status"] != "AWAITING_PRICE":
                raise LocalOrderStateError("Solo se pueden cancelar órdenes AWAITING_PRICE.")

            connection.execute(
                """UPDATE paper_local_order_lifecycle
                SET status='CANCELLED', version=version+1, updated_at=?
                WHERE order_id=? AND status='AWAITING_PRICE' AND version=?""",
                (now, order_id, lifecycle["version"]),
            )
            if connection.execute("SELECT changes()").fetchone()[0] != 1:
                raise LocalOrderStateError("El ciclo de vida cambió; la cancelación fue bloqueada.")
            connection.execute(
                """INSERT INTO paper_local_order_events
                (event_id, order_id, action, idempotency_key, payload, created_at)
                VALUES (?, ?, 'CANCELLED', ?, ?, ?)""",
                (str(uuid4()), order_id, request.idempotency_key,
                 json.dumps({"reason": "USER_CANCELLED", "execution_authorized": False},
                            sort_keys=True, separators=(",", ":")), now),
            )
            result = self._load(connection, order_id, "CANCELLED")
            connection.commit()
            return result
        except sqlite3.IntegrityError as exc:
            connection.rollback()
            raise LocalOrderConflictError("Conflicto de integridad al cancelar la orden PAPER.") from exc
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def list_orders(self) -> tuple[LocalPaperOrder, ...]:
        connection = self._connect()
        try:
            rows = connection.execute(
                """SELECT order_id FROM paper_local_orders
                ORDER BY created_at, order_id"""
            ).fetchall()
            return tuple(self._load(connection, row["order_id"], "READ") for row in rows)
        finally:
            connection.close()

    @staticmethod
    def _load(connection: sqlite3.Connection, order_id: str, decision: str) -> LocalPaperOrder:
        row = connection.execute(
            """SELECT o.*, l.status, l.version
            FROM paper_local_orders o
            JOIN paper_local_order_lifecycle l ON l.order_id=o.order_id
            WHERE o.order_id=?""",
            (order_id,),
        ).fetchone()
        if row is None:
            raise LocalOrderInvariantError("No se pudo reconstruir la orden PAPER.")
        return LocalPaperOrder(
            order_id=row["order_id"], symbol=row["symbol"], side=row["side"],
            trade_action=row["trade_action"], order_type=row["order_type"],
            quantity=Decimal(row["quantity"]), stop_price=Decimal(row["stop_price"]),
            limit_price=Decimal(row["limit_price"]) if row["limit_price"] is not None else None,
            status=row["status"], version=row["version"], created_at=row["created_at"],
            decision=decision,
        )
