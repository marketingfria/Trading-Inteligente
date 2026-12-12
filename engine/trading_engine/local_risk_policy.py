"""Versioned local PAPER risk policies with explicit validation and approval.

A validated/approved policy is configuration only; this module never enables
order creation, reservations, fills, or exchange execution.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from trading_engine.android_database import connect_local_database

_SYMBOL = re.compile(r"^[A-Z0-9]{2,27}USDT$")
_ORDER_TYPES = {"MARKET", "LIMIT"}


class LocalRiskPolicyError(ValueError):
    """A local PAPER risk policy is invalid or cannot be persisted."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _decimal_text(value: str | Decimal, field: str, *, maximum: Decimal) -> str:
    try:
        parsed = value if isinstance(value, Decimal) else Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise LocalRiskPolicyError(f"{field} debe ser un decimal válido.") from exc
    if not parsed.is_finite() or parsed < 0 or parsed > maximum:
        raise LocalRiskPolicyError(f"{field} debe estar entre 0 y {maximum} inclusive.")
    if parsed.as_tuple().exponent < -10:
        raise LocalRiskPolicyError(f"{field} supera los 10 decimales admitidos.")
    rendered = format(parsed, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered or "0"


def _positive_integer(value: int, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise LocalRiskPolicyError(f"{field} debe ser un entero positivo.")
    return value


def _bounded_positive_integer(value: int, field: str, *, maximum: int) -> int:
    parsed = _positive_integer(value, field)
    if parsed > maximum:
        raise LocalRiskPolicyError(f"{field} no puede superar {maximum} segundos con el feed actual.")
    return parsed


def _symbols(values: list[str] | tuple[str, ...]) -> list[str]:
    if not isinstance(values, (list, tuple)) or not values:
        raise LocalRiskPolicyError("allowed_symbols debe contener al menos un símbolo Spot USDT.")
    normalized = []
    for value in values:
        symbol = value.strip().upper() if isinstance(value, str) else ""
        if not _SYMBOL.fullmatch(symbol):
            raise LocalRiskPolicyError("Cada símbolo permitido debe ser un par Spot USDT válido.")
        if symbol in normalized:
            raise LocalRiskPolicyError("allowed_symbols no puede contener duplicados.")
        normalized.append(symbol)
    return sorted(normalized)


def _order_types(values: list[str] | tuple[str, ...]) -> list[str]:
    if not isinstance(values, (list, tuple)) or not values:
        raise LocalRiskPolicyError("allowed_order_types debe incluir MARKET, LIMIT o ambos.")
    normalized = []
    for value in values:
        item = value.strip().upper() if isinstance(value, str) else ""
        if item not in _ORDER_TYPES:
            raise LocalRiskPolicyError("Solo se admiten los tipos PAPER MARKET y LIMIT.")
        if item in normalized:
            raise LocalRiskPolicyError("allowed_order_types no puede contener duplicados.")
        normalized.append(item)
    return sorted(normalized)


def _approval_timestamp(value: str | None) -> str:
    timestamp = value or _utc_now()
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError
        return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    except (AttributeError, ValueError) as exc:
        raise LocalRiskPolicyError("La fecha de aprobación debe incluir zona horaria.") from exc


class SQLiteRiskPolicyStore:
    """Persist explicit drafts; validation and approval are separate operations."""

    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)

    @staticmethod
    def _normalize(
        *, max_risk_per_trade_percent, max_open_exposure_percent,
        max_daily_loss_percent, max_open_orders, max_quote_age_seconds,
        max_spread_bps, allowed_symbols, allowed_order_types,
    ) -> dict:
        return {
            "max_risk_per_trade_percent": _decimal_text(
                max_risk_per_trade_percent, "max_risk_per_trade_percent", maximum=Decimal("100")),
            "max_open_exposure_percent": _decimal_text(
                max_open_exposure_percent, "max_open_exposure_percent", maximum=Decimal("100")),
            "max_daily_loss_percent": _decimal_text(
                max_daily_loss_percent, "max_daily_loss_percent", maximum=Decimal("100")),
            "max_open_orders": _positive_integer(max_open_orders, "max_open_orders"),
            "max_quote_age_seconds": _bounded_positive_integer(
                max_quote_age_seconds, "max_quote_age_seconds", maximum=15
            ),
            "max_spread_bps": _decimal_text(
                max_spread_bps, "max_spread_bps", maximum=Decimal("10000")),
            "allowed_symbols_json": json.dumps(_symbols(allowed_symbols), separators=(",", ":")),
            "allowed_order_types_json": json.dumps(_order_types(allowed_order_types), separators=(",", ":")),
        }

    def create_draft(
        self, *, max_risk_per_trade_percent, max_open_exposure_percent,
        max_daily_loss_percent, max_open_orders, max_quote_age_seconds,
        max_spread_bps, allowed_symbols, allowed_order_types,
    ) -> dict:
        values = self._normalize(
            max_risk_per_trade_percent=max_risk_per_trade_percent,
            max_open_exposure_percent=max_open_exposure_percent,
            max_daily_loss_percent=max_daily_loss_percent,
            max_open_orders=max_open_orders,
            max_quote_age_seconds=max_quote_age_seconds,
            max_spread_bps=max_spread_bps,
            allowed_symbols=allowed_symbols,
            allowed_order_types=allowed_order_types,
        )
        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT COALESCE(MAX(version), 0) AS version FROM paper_local_risk_policies WHERE scope='GLOBAL_PAPER'"
            ).fetchone()
            policy_id = str(uuid4())
            connection.execute(
                """INSERT INTO paper_local_risk_policies
                (policy_id,scope,version,max_risk_per_trade_percent,max_open_exposure_percent,
                 max_daily_loss_percent,max_open_orders,max_quote_age_seconds,max_spread_bps,
                 allowed_symbols_json,allowed_order_types_json,validation_status,status,created_at,
                 approved_at,approved_by,approval_reason)
                VALUES (?,'GLOBAL_PAPER',?,?,?,?,?,?,?,?,?,'PENDING','DRAFT',?,NULL,NULL,NULL)""",
                (policy_id, int(row["version"]) + 1, values["max_risk_per_trade_percent"],
                 values["max_open_exposure_percent"], values["max_daily_loss_percent"],
                 values["max_open_orders"], values["max_quote_age_seconds"], values["max_spread_bps"],
                 values["allowed_symbols_json"], values["allowed_order_types_json"], _utc_now()),
            )
            saved = connection.execute(
                "SELECT * FROM paper_local_risk_policies WHERE policy_id=?", (policy_id,)
            ).fetchone()
            connection.commit()
            return dict(saved)
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def validate(self, policy_id: str) -> dict:
        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM paper_local_risk_policies WHERE policy_id=?", (policy_id,)
            ).fetchone()
            if row is None:
                raise LocalRiskPolicyError("No existe la versión de política indicada.")
            if row["status"] != "DRAFT":
                raise LocalRiskPolicyError("Solo se puede validar una política DRAFT.")
            latest = connection.execute(
                """SELECT policy_id FROM paper_local_risk_policies
                WHERE scope='GLOBAL_PAPER' ORDER BY version DESC LIMIT 1"""
            ).fetchone()
            if latest is None or latest["policy_id"] != policy_id:
                raise LocalRiskPolicyError("Solo se puede validar la versión más reciente de la política.")
            if row["validation_status"] == "VALIDATED":
                connection.commit()
                return dict(row)
            # Re-validate the stored snapshot; do not trust values merely because
            # they passed through create_draft or came from a caller.
            symbols = json.loads(row["allowed_symbols_json"])
            order_types = json.loads(row["allowed_order_types_json"])
            normalized = self._normalize(
                max_risk_per_trade_percent=row["max_risk_per_trade_percent"],
                max_open_exposure_percent=row["max_open_exposure_percent"],
                max_daily_loss_percent=row["max_daily_loss_percent"],
                max_open_orders=row["max_open_orders"],
                max_quote_age_seconds=row["max_quote_age_seconds"],
                max_spread_bps=row["max_spread_bps"],
                allowed_symbols=symbols,
                allowed_order_types=order_types,
            )
            for field, value in normalized.items():
                if row[field] != value:
                    raise LocalRiskPolicyError(f"{field} no está normalizado; cree un nuevo borrador.")
            connection.execute(
                """UPDATE paper_local_risk_policies SET validation_status='VALIDATED'
                WHERE policy_id=? AND status='DRAFT' AND validation_status='PENDING'""",
                (policy_id,),
            )
            saved = connection.execute(
                "SELECT * FROM paper_local_risk_policies WHERE policy_id=?", (policy_id,)
            ).fetchone()
            connection.commit()
            return dict(saved)
        except (json.JSONDecodeError, TypeError) as exc:
            if connection.in_transaction:
                connection.rollback()
            raise LocalRiskPolicyError("La configuración JSON almacenada no es válida.") from exc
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
        actor = approved_by.strip() if isinstance(approved_by, str) else ""
        reason = approval_reason.strip() if isinstance(approval_reason, str) else ""
        if not actor or len(actor) > 128 or not reason or len(reason) > 500:
            raise LocalRiskPolicyError("Responsable y motivo de aprobación son obligatorios.")
        timestamp = _approval_timestamp(approved_at)
        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            connection.execute("BEGIN IMMEDIATE")
            target = connection.execute(
                "SELECT * FROM paper_local_risk_policies WHERE policy_id=?", (policy_id,)
            ).fetchone()
            if target is None:
                raise LocalRiskPolicyError("No existe la versión de política indicada.")
            if target["status"] == "APPROVED":
                if target["approved_by"] == actor and target["approval_reason"] == reason:
                    connection.commit()
                    return dict(target)
                raise LocalRiskPolicyError("La política ya está aprobada e inmutable.")
            if target["status"] != "DRAFT" or target["validation_status"] != "VALIDATED":
                raise LocalRiskPolicyError("La política debe estar VALIDATED antes de aprobarse.")
            latest = connection.execute(
                """SELECT policy_id FROM paper_local_risk_policies
                WHERE scope='GLOBAL_PAPER' ORDER BY version DESC LIMIT 1"""
            ).fetchone()
            if latest is None or latest["policy_id"] != policy_id:
                raise LocalRiskPolicyError("La política dejó de ser la versión más reciente.")
            connection.execute(
                """UPDATE paper_local_risk_policies SET status='RETIRED'
                WHERE scope='GLOBAL_PAPER' AND status='APPROVED'"""
            )
            connection.execute(
                """UPDATE paper_local_risk_policies
                SET status='APPROVED',approved_at=?,approved_by=?,approval_reason=?
                WHERE policy_id=? AND status='DRAFT' AND validation_status='VALIDATED'""",
                (timestamp, actor, reason, policy_id),
            )
            saved = connection.execute(
                "SELECT * FROM paper_local_risk_policies WHERE policy_id=?", (policy_id,)
            ).fetchone()
            connection.commit()
            return dict(saved)
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def approved(self) -> dict | None:
        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            rows = connection.execute(
                "SELECT * FROM paper_local_risk_policies WHERE scope='GLOBAL_PAPER' AND status='APPROVED'"
            ).fetchall()
            if len(rows) > 1:
                raise LocalRiskPolicyError("Hay varias políticas de riesgo globales aprobadas.")
            latest = connection.execute(
                "SELECT policy_id,status FROM paper_local_risk_policies WHERE scope='GLOBAL_PAPER' ORDER BY version DESC LIMIT 1"
            ).fetchone()
            if latest is None or latest["status"] != "APPROVED":
                return None
            if not rows or rows[0]["policy_id"] != latest["policy_id"]:
                raise LocalRiskPolicyError("La aprobación no corresponde a la versión más reciente.")
            return dict(rows[0])
        finally:
            connection.close()

    def latest(self) -> dict | None:
        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            row = connection.execute(
                "SELECT * FROM paper_local_risk_policies WHERE scope='GLOBAL_PAPER' ORDER BY version DESC LIMIT 1"
            ).fetchone()
            return dict(row) if row is not None else None
        finally:
            connection.close()
