"""Local versioned PAPER cost-policy drafts for Android.

Draft creation never approves a policy or enables reservations/execution.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from trading_engine.android_database import connect_local_database

_SYMBOL = re.compile(r"^[A-Z0-9]{5,32}$")


class LocalCostPolicyError(ValueError):
    """A local cost-policy draft is invalid or cannot be persisted."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _rate(value: str | Decimal, field: str) -> str:
    try:
        parsed = value if isinstance(value, Decimal) else Decimal(value)
        rendered = format(parsed, "f")
        if "." in rendered:
            rendered = rendered.rstrip("0").rstrip(".")
        if rendered in ("", "-0", "+0"):
            rendered = "0"
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise LocalCostPolicyError(f"{field} no es una tasa decimal válida.") from exc
    if not parsed.is_finite() or parsed < 0 or parsed >= 1:
        raise LocalCostPolicyError(f"{field} debe estar entre 0 inclusive y 1 exclusive.")
    if parsed.as_tuple().exponent < -10:
        raise LocalCostPolicyError(f"{field} supera los 10 decimales admitidos.")
    return rendered


class SQLiteCostPolicyStore:
    """Create immutable, versioned DRAFT policies; approval is a separate action."""

    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)

    def create_draft(self, symbol: str, fee_rate: str | Decimal, slippage_buffer_rate: str | Decimal) -> dict:
        normalized = symbol.strip().upper() if isinstance(symbol, str) else ""
        if not _SYMBOL.fullmatch(normalized) or not normalized.endswith("USDT"):
            raise LocalCostPolicyError("Solo se admiten símbolos Spot cotizados en USDT.")
        fee = _rate(fee_rate, "fee_rate")
        slippage = _rate(slippage_buffer_rate, "slippage_buffer_rate")
        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT COALESCE(MAX(version), 0) AS version
                FROM paper_local_cost_policies WHERE symbol=? AND quote_currency='USDT'""",
                (normalized,),
            ).fetchone()
            version = int(row["version"]) + 1
            policy_id = str(uuid4())
            connection.execute(
                """INSERT INTO paper_local_cost_policies
                (policy_id,symbol,quote_currency,version,fee_rate,slippage_buffer_rate,
                 status,created_at,approved_at,approved_by,approval_reason)
                VALUES (?,?, 'USDT', ?, ?, ?, 'DRAFT', ?, NULL, NULL, NULL)""",
                (policy_id, normalized, version, fee, slippage, _utc_now()),
            )
            saved = connection.execute(
                "SELECT * FROM paper_local_cost_policies WHERE policy_id=?", (policy_id,)
            ).fetchone()
            connection.commit()
            return dict(saved)
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def approve(
        self, policy_id: str, *, approved_by: str, approval_reason: str,
        approved_at: str | None = None,
    ) -> dict:
        """Explicitly approve a draft and retire the previous approved version atomically."""
        actor = approved_by.strip() if isinstance(approved_by, str) else ""
        reason = approval_reason.strip() if isinstance(approval_reason, str) else ""
        if not actor or len(actor) > 128 or not reason or len(reason) > 500:
            raise LocalCostPolicyError("Responsable y motivo de aprobación son obligatorios.")
        timestamp = approved_at or _utc_now()
        try:
            parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError
            timestamp = parsed.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
        except (AttributeError, ValueError) as exc:
            raise LocalCostPolicyError("La fecha de aprobación debe incluir zona horaria.") from exc

        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            connection.execute("BEGIN IMMEDIATE")
            target = connection.execute(
                "SELECT * FROM paper_local_cost_policies WHERE policy_id=?", (policy_id,)
            ).fetchone()
            if target is None:
                raise LocalCostPolicyError("No existe la versión de política indicada.")
            if target["status"] == "APPROVED":
                if target["approved_by"] == actor and target["approval_reason"] == reason:
                    connection.commit()
                    return dict(target)
                raise LocalCostPolicyError("La política ya está aprobada e inmutable.")
            if target["status"] != "DRAFT":
                raise LocalCostPolicyError("Solo se puede aprobar una política DRAFT.")
            latest = connection.execute(
                """SELECT policy_id FROM paper_local_cost_policies
                WHERE symbol=? AND quote_currency='USDT' ORDER BY version DESC LIMIT 1""",
                (target["symbol"],),
            ).fetchone()
            if latest is None or latest["policy_id"] != policy_id:
                raise LocalCostPolicyError("La política dejó de ser la versión más reciente del mercado.")
            connection.execute(
                """UPDATE paper_local_cost_policies
                SET status='RETIRED'
                WHERE symbol=? AND quote_currency='USDT' AND status='APPROVED'""",
                (target["symbol"],),
            )
            connection.execute(
                """UPDATE paper_local_cost_policies
                SET status='APPROVED', approved_at=?, approved_by=?, approval_reason=?
                WHERE policy_id=? AND status='DRAFT'""",
                (timestamp, actor, reason, policy_id),
            )
            saved = connection.execute(
                "SELECT * FROM paper_local_cost_policies WHERE policy_id=?", (policy_id,)
            ).fetchone()
            connection.commit()
            return dict(saved)
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def approved(self, symbol: str) -> dict | None:
        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            rows = connection.execute(
                """SELECT * FROM paper_local_cost_policies
                WHERE symbol=? AND quote_currency='USDT' AND status='APPROVED'""",
                (symbol.strip().upper(),),
            ).fetchall()
            if len(rows) > 1:
                raise LocalCostPolicyError("Hay varias políticas aprobadas para el mismo mercado.")
            latest = connection.execute(
                """SELECT policy_id,status FROM paper_local_cost_policies
                WHERE symbol=? AND quote_currency='USDT' ORDER BY version DESC LIMIT 1""",
                (symbol.strip().upper(),),
            ).fetchone()
            if latest is None or latest["status"] != "APPROVED":
                return None
            if not rows or rows[0]["policy_id"] != latest["policy_id"]:
                raise LocalCostPolicyError("La aprobación no corresponde a la versión más reciente.")
            return dict(rows[0])
        finally:
            connection.close()

    def latest(self, symbol: str) -> dict | None:
        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            row = connection.execute(
                """SELECT * FROM paper_local_cost_policies
                WHERE symbol=? AND quote_currency='USDT' ORDER BY version DESC LIMIT 1""",
                (symbol.strip().upper(),),
            ).fetchone()
            return dict(row) if row is not None else None
        finally:
            connection.close()
