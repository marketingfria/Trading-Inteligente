"""Read-only Binance Spot exchange filters and local PAPER rule snapshots.

Captured rules are always stored as DRAFT/PENDING. This module never approves
rules, estimates fees, reserves cash, creates fills, or authorizes execution.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import re
import sqlite3
from pathlib import Path
from uuid import uuid4

from trading_engine.android_database import connect_local_database
from trading_engine.local_store import canonical_decimal
from trading_engine.market_history import _get_json

_SYMBOL = re.compile(r"^[A-Z0-9]{5,20}$")
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class PublicMarketRulesError(ValueError):
    """Public exchange filters are missing, ambiguous, or invalid."""


class LocalMarketRulesError(RuntimeError):
    """A local market-rule snapshot could not be stored or read safely."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _json_no_float(value: str):
    raise PublicMarketRulesError("Binance exchangeInfo contiene un número JSON float.")


def _decimal(value, field: str, *, allow_zero: bool = False) -> str:
    if not isinstance(value, str):
        raise PublicMarketRulesError(f"{field} debe ser texto decimal.")
    try:
        result = Decimal(value)
        rendered = canonical_decimal(result)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise PublicMarketRulesError(f"{field} no es un decimal válido.") from exc
    if not result.is_finite() or result < 0 or (result == 0 and not allow_zero):
        raise PublicMarketRulesError(f"{field} está fuera de rango.")
    return rendered


def parse_binance_spot_market_rule(raw_payload: bytes, symbol: str, *, captured_at: str | None = None) -> dict:
    """Parse one exchangeInfo symbol into exact filter values; never approve it."""
    if not isinstance(symbol, str) or _SYMBOL.fullmatch(symbol) is None or not symbol.endswith("USDT"):
        raise PublicMarketRulesError("Solo se admiten símbolos Spot USDT normalizados.")
    if not isinstance(raw_payload, bytes) or not raw_payload or len(raw_payload) > _MAX_RESPONSE_BYTES:
        raise PublicMarketRulesError("exchangeInfo está vacío o supera el tamaño permitido.")
    try:
        payload = json.loads(raw_payload.decode("utf-8"), parse_float=_json_no_float, parse_constant=_json_no_float)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PublicMarketRulesError("exchangeInfo no contiene JSON válido.") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("symbols"), list) or len(payload["symbols"]) != 1:
        raise PublicMarketRulesError("exchangeInfo debe devolver exactamente un símbolo.")
    item = payload["symbols"][0]
    if not isinstance(item, dict) or item.get("symbol") != symbol:
        raise PublicMarketRulesError("La respuesta no corresponde al símbolo solicitado.")
    if item.get("status") != "TRADING" or item.get("isSpotTradingAllowed") is not True:
        raise PublicMarketRulesError("El símbolo no está habilitado para Spot trading.")
    base, quote = item.get("baseAsset"), item.get("quoteAsset")
    if not isinstance(base, str) or not re.fullmatch(r"[A-Z0-9]{1,20}", base) or quote != "USDT" or symbol != base + quote:
        raise PublicMarketRulesError("La identidad base/quote del símbolo no es coherente.")
    filters = item.get("filters")
    if not isinstance(filters, list):
        raise PublicMarketRulesError("Falta la lista de filtros.")
    by_type = {}
    for entry in filters:
        if not isinstance(entry, dict) or not isinstance(entry.get("filterType"), str):
            raise PublicMarketRulesError("Existe un filtro mal formado.")
        kind = entry["filterType"]
        if kind in by_type:
            raise PublicMarketRulesError(f"Filtro duplicado: {kind}.")
        by_type[kind] = entry
    required = ("PRICE_FILTER", "LOT_SIZE")
    if any(name not in by_type for name in required):
        raise PublicMarketRulesError("Faltan PRICE_FILTER o LOT_SIZE.")
    if ("MIN_NOTIONAL" in by_type) == ("NOTIONAL" in by_type):
        raise PublicMarketRulesError("Debe existir exactamente un filtro MIN_NOTIONAL o NOTIONAL.")
    price, lot = by_type["PRICE_FILTER"], by_type["LOT_SIZE"]
    notional = by_type.get("MIN_NOTIONAL") or by_type.get("NOTIONAL")
    fields = {
        "tick_size": _decimal(price.get("tickSize"), "tickSize"),
        "min_price": _decimal(price.get("minPrice"), "minPrice", allow_zero=True),
        "max_price": _decimal(price.get("maxPrice"), "maxPrice", allow_zero=True),
        "step_size": _decimal(lot.get("stepSize"), "stepSize"),
        "min_quantity": _decimal(lot.get("minQty"), "minQty"),
        "max_quantity": _decimal(lot.get("maxQty"), "maxQty"),
        "min_notional": _decimal(notional.get("minNotional"), "minNotional"),
    }
    if Decimal(fields["tick_size"]) <= 0 or Decimal(fields["step_size"]) <= 0:
        raise PublicMarketRulesError("tickSize y stepSize deben ser positivos.")
    if Decimal(fields["max_price"]) and Decimal(fields["max_price"]) < Decimal(fields["min_price"]):
        raise PublicMarketRulesError("El rango de precios está invertido.")
    if Decimal(fields["max_quantity"]) < Decimal(fields["min_quantity"]):
        raise PublicMarketRulesError("El rango de cantidades está invertido.")
    percent = by_type.get("PERCENT_PRICE")
    percent_fields = (None, None, None)
    if percent is not None:
        up = _decimal(percent.get("multiplierUp"), "multiplierUp")
        down = _decimal(percent.get("multiplierDown"), "multiplierDown")
        mins = percent.get("avgPriceMins")
        if isinstance(mins, bool) or not isinstance(mins, int) or mins < 0:
            raise PublicMarketRulesError("avgPriceMins no es válido.")
        percent_fields = (up, down, mins)
    timestamp = captured_at or _utc_now()
    try:
        parsed_time = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if parsed_time.tzinfo is None:
            raise ValueError
        timestamp = parsed_time.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    except (AttributeError, ValueError) as exc:
        raise PublicMarketRulesError("captured_at debe incluir zona horaria.") from exc
    return {
        "symbol": symbol, "base_asset": base, "quote_currency": quote,
        "provider": "BINANCE_SPOT", "source_reference": f"exchangeInfo:{symbol}",
        "captured_at": timestamp, **fields,
        "percent_price_multiplier_up": percent_fields[0],
        "percent_price_multiplier_down": percent_fields[1],
        "percent_price_avg_price_mins": percent_fields[2],
        "validation_status": "PENDING", "status": "DRAFT",
    }


def fetch_public_spot_market_rule(symbol: str) -> dict:
    """Fetch exchangeInfo over the public unauthenticated Binance market endpoint."""
    if not isinstance(symbol, str) or _SYMBOL.fullmatch(symbol) is None or not symbol.endswith("USDT"):
        raise PublicMarketRulesError("Solo se admiten símbolos Spot USDT.")
    try:
        raw = _get_json("/api/v3/exchangeInfo", {"symbol": symbol})
        return parse_binance_spot_market_rule(raw, symbol)
    except PublicMarketRulesError:
        raise
    except Exception as exc:
        raise PublicMarketRulesError("No se pudieron consultar las reglas públicas de Binance Spot.") from exc


class SQLiteMarketRulesStore:
    """Append-only versioned local rules; captured records remain DRAFT/PENDING."""
    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)

    def save(self, rule: dict) -> dict:
        required = ("symbol", "base_asset", "quote_currency", "provider", "source_reference",
                    "captured_at", "tick_size", "min_price", "max_price", "step_size",
                    "min_quantity", "max_quantity", "min_notional")
        if not isinstance(rule, dict) or any(key not in rule for key in required):
            raise LocalMarketRulesError("La regla está incompleta.")
        if rule.get("provider") != "BINANCE_SPOT" or rule.get("quote_currency") != "USDT":
            raise LocalMarketRulesError("Proveedor o quote currency no admitido.")
        if rule.get("status") != "DRAFT" or rule.get("validation_status") != "PENDING":
            raise LocalMarketRulesError("Las reglas capturadas deben permanecer DRAFT/PENDING.")
        numeric = {key: _decimal(rule[key], key, allow_zero=key in ("min_price", "max_price"))
                   for key in ("tick_size", "min_price", "max_price", "step_size", "min_quantity", "max_quantity", "min_notional")}
        percent_up = rule.get("percent_price_multiplier_up")
        percent_down = rule.get("percent_price_multiplier_down")
        percent_mins = rule.get("percent_price_avg_price_mins")
        if (percent_up is None) != (percent_down is None) or (percent_up is None) != (percent_mins is None):
            raise LocalMarketRulesError("El filtro PERCENT_PRICE está incompleto.")
        if percent_up is not None:
            percent_up = _decimal(percent_up, "multiplierUp")
            percent_down = _decimal(percent_down, "multiplierDown")
            if isinstance(percent_mins, bool) or not isinstance(percent_mins, int) or percent_mins < 0:
                raise LocalMarketRulesError("avgPriceMins no es válido.")
        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                """SELECT * FROM paper_local_market_rules
                WHERE symbol=? AND quote_currency=? ORDER BY version DESC LIMIT 1""",
                (rule["symbol"], "USDT"),
            ).fetchone()
            values = (
                rule["symbol"], "USDT", rule["base_asset"], rule["provider"], rule["source_reference"],
                rule["captured_at"], numeric["tick_size"], numeric["min_price"], numeric["max_price"],
                numeric["step_size"], numeric["min_quantity"], numeric["max_quantity"], numeric["min_notional"],
                percent_up, percent_down, percent_mins,
            )
            if existing is not None and tuple(existing[k] for k in (
                "symbol","quote_currency","base_asset","provider","source_reference","captured_at",
                "tick_size","min_price","max_price","step_size","min_quantity","max_quantity",
                "min_notional","percent_price_multiplier_up","percent_price_multiplier_down",
                "percent_price_avg_price_mins")) == values:
                connection.commit()
                return dict(existing)
            version = 1 if existing is None else int(existing["version"]) + 1
            rule_id = str(uuid4())
            connection.execute(
                """INSERT INTO paper_local_market_rules
                (rule_id,symbol,quote_currency,base_asset,version,provider,source_reference,captured_at,
                 tick_size,min_price,max_price,step_size,min_quantity,max_quantity,min_notional,
                 percent_price_multiplier_up,percent_price_multiplier_down,percent_price_avg_price_mins,
                 validation_status,status,created_at,approved_at,approved_by,approval_reason)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'PENDING','DRAFT',?,NULL,NULL,NULL)""",
                (rule_id, rule["symbol"], "USDT", rule["base_asset"], version, rule["provider"],
                 rule["source_reference"], rule["captured_at"], numeric["tick_size"], numeric["min_price"],
                 numeric["max_price"], numeric["step_size"], numeric["min_quantity"], numeric["max_quantity"],
                 numeric["min_notional"], percent_up, percent_down, percent_mins, _utc_now()),
            )
            row = connection.execute("SELECT * FROM paper_local_market_rules WHERE rule_id=?", (rule_id,)).fetchone()
            connection.commit()
            return dict(row)
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def latest(self, symbol: str) -> dict | None:
        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            row = connection.execute(
                """SELECT * FROM paper_local_market_rules
                WHERE symbol=? AND quote_currency='USDT' ORDER BY version DESC LIMIT 1""",
                (symbol,),
            ).fetchone()
            return dict(row) if row is not None else None
        finally:
            connection.close()


    @staticmethod
    def _validate_snapshot(row: dict, *, now: datetime | None = None) -> None:
        """Fail closed unless the latest public snapshot is internally consistent and fresh."""
        if row.get("provider") != "BINANCE_SPOT" or row.get("source_reference") != f"exchangeInfo:{row.get('symbol')}":
            raise LocalMarketRulesError("La procedencia de la regla no coincide con Binance Spot.")
        symbol = row.get("symbol")
        base = row.get("base_asset")
        if (not isinstance(symbol, str) or not symbol.endswith("USDT")
                or row.get("quote_currency") != "USDT"
                or not isinstance(base, str) or symbol != base + "USDT"):
            raise LocalMarketRulesError("La identidad de mercado no es coherente.")
        try:
            captured = datetime.fromisoformat(str(row["captured_at"]).replace("Z", "+00:00"))
            if captured.tzinfo is None:
                raise ValueError
            captured = captured.astimezone(timezone.utc)
        except (KeyError, TypeError, ValueError) as exc:
            raise LocalMarketRulesError("La fecha de captura no tiene una zona horaria válida.") from exc
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            raise LocalMarketRulesError("La hora de validación debe incluir zona horaria.")
        age_seconds = (current.astimezone(timezone.utc) - captured).total_seconds()
        if age_seconds < -60:
            raise LocalMarketRulesError("La captura tiene una fecha futura no válida.")
        if age_seconds > 900:
            raise LocalMarketRulesError("Las reglas tienen más de 15 minutos; actualízalas antes de validar.")
        try:
            values = {
                key: Decimal(str(row[key]))
                for key in ("tick_size", "min_price", "max_price", "step_size",
                            "min_quantity", "max_quantity", "min_notional")
            }
            if any(not value.is_finite() for value in values.values()):
                raise ValueError
            if (values["tick_size"] <= 0 or values["step_size"] <= 0
                    or values["min_quantity"] <= 0 or values["max_quantity"] < values["min_quantity"]
                    or values["min_notional"] <= 0
                    or (values["max_price"] > 0 and values["max_price"] < values["min_price"])):
                raise ValueError
            percent = (row.get("percent_price_multiplier_up"),
                       row.get("percent_price_multiplier_down"),
                       row.get("percent_price_avg_price_mins"))
            if any(value is not None for value in percent):
                if not all(value is not None for value in percent):
                    raise ValueError
                up, down, minutes = Decimal(str(percent[0])), Decimal(str(percent[1])), percent[2]
                if (not up.is_finite() or not down.is_finite() or up <= 0 or down <= 0
                        or isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 0):
                    raise ValueError
        except (KeyError, InvalidOperation, TypeError, ValueError) as exc:
            raise LocalMarketRulesError("Los filtros de mercado están incompletos o son incoherentes.") from exc

    def validate(self, rule_id: str, *, now: datetime | None = None) -> dict:
        """Mark only the latest fresh and coherent DRAFT as VALIDATED."""
        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM paper_local_market_rules WHERE rule_id=?", (rule_id,)
            ).fetchone()
            if row is None:
                raise LocalMarketRulesError("No existe la versión de reglas indicada.")
            snapshot = dict(row)
            latest = connection.execute(
                """SELECT rule_id FROM paper_local_market_rules
                WHERE symbol=? AND quote_currency='USDT' ORDER BY version DESC LIMIT 1""",
                (snapshot["symbol"],),
            ).fetchone()
            if latest is None or latest["rule_id"] != rule_id:
                raise LocalMarketRulesError("Solo se puede validar la versión más reciente del mercado.")
            if snapshot["status"] != "DRAFT":
                raise LocalMarketRulesError("Solo se pueden validar reglas en estado DRAFT.")
            if snapshot["validation_status"] == "VALIDATED":
                self._validate_snapshot(snapshot, now=now)
                connection.commit()
                return snapshot
            if snapshot["validation_status"] != "PENDING":
                raise LocalMarketRulesError("El estado de validación no es válido.")
            self._validate_snapshot(snapshot, now=now)
            connection.execute(
                """UPDATE paper_local_market_rules SET validation_status='VALIDATED'
                WHERE rule_id=? AND status='DRAFT' AND validation_status='PENDING'""",
                (rule_id,),
            )
            validated = connection.execute(
                "SELECT * FROM paper_local_market_rules WHERE rule_id=?", (rule_id,)
            ).fetchone()
            connection.commit()
            return dict(validated)
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def approve(
        self, rule_id: str, *, approved_by: str, approval_reason: str,
        approved_at: str | None = None, now: datetime | None = None,
    ) -> dict:
        """Explicitly approve a fresh validated latest rule and retire the previous one."""
        actor = approved_by.strip() if isinstance(approved_by, str) else ""
        reason = approval_reason.strip() if isinstance(approval_reason, str) else ""
        if not actor or len(actor) > 128 or not reason or len(reason) > 500:
            raise LocalMarketRulesError("Responsable y motivo de aprobación son obligatorios.")
        timestamp = approved_at or _utc_now()
        try:
            parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError
            timestamp = parsed.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
        except (AttributeError, ValueError) as exc:
            raise LocalMarketRulesError("La fecha de aprobación debe incluir zona horaria.") from exc
        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            connection.execute("BEGIN IMMEDIATE")
            target = connection.execute(
                "SELECT * FROM paper_local_market_rules WHERE rule_id=?", (rule_id,)
            ).fetchone()
            if target is None:
                raise LocalMarketRulesError("No existe la versión de reglas indicada.")
            target = dict(target)
            if target["status"] == "APPROVED":
                if target["approved_by"] == actor and target["approval_reason"] == reason:
                    self._validate_snapshot(target, now=now)
                    connection.commit()
                    return target
                raise LocalMarketRulesError("La regla ya está aprobada e inmutable.")
            if target["status"] != "DRAFT" or target["validation_status"] != "VALIDATED":
                raise LocalMarketRulesError("Solo se puede aprobar una regla DRAFT ya validada.")
            latest = connection.execute(
                """SELECT rule_id FROM paper_local_market_rules
                WHERE symbol=? AND quote_currency='USDT' ORDER BY version DESC LIMIT 1""",
                (target["symbol"],),
            ).fetchone()
            if latest is None or latest["rule_id"] != rule_id:
                raise LocalMarketRulesError("La regla dejó de ser la versión más reciente.")
            self._validate_snapshot(target, now=now)
            connection.execute(
                """UPDATE paper_local_market_rules SET status='RETIRED'
                WHERE symbol=? AND quote_currency='USDT' AND status='APPROVED'""",
                (target["symbol"],),
            )
            connection.execute(
                """UPDATE paper_local_market_rules
                SET status='APPROVED', approved_at=?, approved_by=?, approval_reason=?
                WHERE rule_id=? AND status='DRAFT' AND validation_status='VALIDATED'""",
                (timestamp, actor, reason, rule_id),
            )
            saved = connection.execute(
                "SELECT * FROM paper_local_market_rules WHERE rule_id=?", (rule_id,)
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
                """SELECT * FROM paper_local_market_rules
                WHERE symbol=? AND quote_currency='USDT' AND status='APPROVED'""",
                (symbol.strip().upper(),),
            ).fetchall()
            if len(rows) > 1:
                raise LocalMarketRulesError("Hay varias versiones de reglas aprobadas para el mismo mercado.")
            latest = connection.execute(
                """SELECT rule_id,status FROM paper_local_market_rules
                WHERE symbol=? AND quote_currency='USDT' ORDER BY version DESC LIMIT 1""",
                (symbol.strip().upper(),),
            ).fetchone()
            if latest is None or latest["status"] != "APPROVED":
                return None
            if not rows or rows[0]["rule_id"] != latest["rule_id"]:
                raise LocalMarketRulesError("La aprobación no corresponde a la versión más reciente.")
            self._validate_snapshot(dict(rows[0]))
            return dict(rows[0])
        finally:
            connection.close()
