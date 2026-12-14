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


def _filter_bool(value, field: str) -> int:
    if not isinstance(value, bool):
        raise PublicMarketRulesError(f"{field} debe ser booleano.")
    return int(value)


def _filter_minutes(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise PublicMarketRulesError(f"{field} no es válido.")
    return value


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
        mins = _filter_minutes(percent.get("avgPriceMins"), "PERCENT_PRICE.avgPriceMins")
        percent_fields = (up, down, mins)

    market_lot = by_type.get("MARKET_LOT_SIZE")
    market_lot_fields = (None, None, None)
    if market_lot is not None:
        market_lot_fields = (
            _decimal(market_lot.get("stepSize"), "MARKET_LOT_SIZE.stepSize"),
            _decimal(market_lot.get("minQty"), "MARKET_LOT_SIZE.minQty"),
            _decimal(market_lot.get("maxQty"), "MARKET_LOT_SIZE.maxQty"),
        )
        if (Decimal(market_lot_fields[0]) <= 0
                or Decimal(market_lot_fields[2]) < Decimal(market_lot_fields[1])):
            raise PublicMarketRulesError("MARKET_LOT_SIZE tiene límites incoherentes.")

    notional_type = "MIN_NOTIONAL" if "MIN_NOTIONAL" in by_type else "NOTIONAL"
    notional_avg = _filter_minutes(notional.get("avgPriceMins"), f"{notional_type}.avgPriceMins")
    if notional_type == "MIN_NOTIONAL":
        apply_min_market = _filter_bool(notional.get("applyToMarket"), "MIN_NOTIONAL.applyToMarket")
        apply_max_market = None
        notional_max = None
    else:
        apply_min_market = _filter_bool(notional.get("applyMinToMarket"), "NOTIONAL.applyMinToMarket")
        apply_max_market = _filter_bool(notional.get("applyMaxToMarket"), "NOTIONAL.applyMaxToMarket")
        notional_max = _decimal(notional.get("maxNotional"), "NOTIONAL.maxNotional")
        if Decimal(notional_max) < Decimal(fields["min_notional"]):
            raise PublicMarketRulesError("NOTIONAL.maxNotional es inferior a minNotional.")

    by_side = by_type.get("PERCENT_PRICE_BY_SIDE")
    by_side_fields = (None, None, None, None, None)
    if by_side is not None:
        by_side_fields = (
            _decimal(by_side.get("bidMultiplierUp"), "PERCENT_PRICE_BY_SIDE.bidMultiplierUp"),
            _decimal(by_side.get("bidMultiplierDown"), "PERCENT_PRICE_BY_SIDE.bidMultiplierDown"),
            _decimal(by_side.get("askMultiplierUp"), "PERCENT_PRICE_BY_SIDE.askMultiplierUp"),
            _decimal(by_side.get("askMultiplierDown"), "PERCENT_PRICE_BY_SIDE.askMultiplierDown"),
            _filter_minutes(by_side.get("avgPriceMins"), "PERCENT_PRICE_BY_SIDE.avgPriceMins"),
        )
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
        "filter_contract_version": 2,
        "market_lot_step_size": market_lot_fields[0],
        "market_lot_min_quantity": market_lot_fields[1],
        "market_lot_max_quantity": market_lot_fields[2],
        "notional_filter_type": notional_type,
        "notional_max": notional_max,
        "notional_apply_min_to_market": apply_min_market,
        "notional_apply_max_to_market": apply_max_market,
        "notional_avg_price_mins": notional_avg,
        "percent_price_by_side_bid_multiplier_up": by_side_fields[0],
        "percent_price_by_side_bid_multiplier_down": by_side_fields[1],
        "percent_price_by_side_ask_multiplier_up": by_side_fields[2],
        "percent_price_by_side_ask_multiplier_down": by_side_fields[3],
        "percent_price_by_side_avg_price_mins": by_side_fields[4],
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
        if rule.get("filter_contract_version") != 2:
            raise LocalMarketRulesError("La captura no contiene el contrato completo de filtros Spot.")
        numeric = {key: _decimal(rule[key], key, allow_zero=key in ("min_price", "max_price"))
                   for key in ("tick_size", "min_price", "max_price", "step_size", "min_quantity", "max_quantity", "min_notional")}
        market_lot_values = tuple(rule.get(key) for key in (
            "market_lot_step_size", "market_lot_min_quantity", "market_lot_max_quantity"))
        if any(value is not None for value in market_lot_values):
            if not all(value is not None for value in market_lot_values):
                raise LocalMarketRulesError("MARKET_LOT_SIZE está incompleto.")
            market_lot_values = tuple(_decimal(value, key) for value, key in zip(
                market_lot_values, ("MARKET_LOT_SIZE.stepSize", "MARKET_LOT_SIZE.minQty", "MARKET_LOT_SIZE.maxQty")))
            if Decimal(market_lot_values[0]) <= 0 or Decimal(market_lot_values[2]) < Decimal(market_lot_values[1]):
                raise LocalMarketRulesError("MARKET_LOT_SIZE tiene límites incoherentes.")
        notional_type = rule.get("notional_filter_type")
        notional_max = rule.get("notional_max")
        if notional_type not in ("MIN_NOTIONAL", "NOTIONAL"):
            raise LocalMarketRulesError("El tipo de filtro notional no es válido.")
        notional_avg = rule.get("notional_avg_price_mins")
        if isinstance(notional_avg, bool) or not isinstance(notional_avg, int) or notional_avg < 0:
            raise LocalMarketRulesError("notional_avg_price_mins no es válido.")
        apply_min = rule.get("notional_apply_min_to_market")
        apply_max = rule.get("notional_apply_max_to_market")
        if not isinstance(apply_min, int) or isinstance(apply_min, bool) or apply_min not in (0, 1):
            raise LocalMarketRulesError("La aplicación del mínimo notional a MARKET no es válida.")
        if notional_type == "MIN_NOTIONAL":
            if apply_max is not None or notional_max is not None:
                raise LocalMarketRulesError("MIN_NOTIONAL no admite límite máximo.")
        else:
            if not isinstance(apply_max, int) or isinstance(apply_max, bool) or apply_max not in (0, 1):
                raise LocalMarketRulesError("La aplicación del máximo notional a MARKET no es válida.")
            notional_max = _decimal(notional_max, "NOTIONAL.maxNotional")
            maximum = Decimal(notional_max)
            if maximum < Decimal(numeric["min_notional"]):
                raise LocalMarketRulesError("NOTIONAL.maxNotional es inferior a minNotional.")
        by_side_keys = (
            "percent_price_by_side_bid_multiplier_up", "percent_price_by_side_bid_multiplier_down",
            "percent_price_by_side_ask_multiplier_up", "percent_price_by_side_ask_multiplier_down",
            "percent_price_by_side_avg_price_mins",
        )
        by_side_values = tuple(rule.get(key) for key in by_side_keys)
        if any(value is not None for value in by_side_values):
            if not all(value is not None for value in by_side_values):
                raise LocalMarketRulesError("PERCENT_PRICE_BY_SIDE está incompleto.")
            by_side_values = tuple(_decimal(value, key) for key, value in zip(
                by_side_keys[:4], by_side_values[:4])) + (by_side_values[4],)
            if isinstance(by_side_values[4], bool) or not isinstance(by_side_values[4], int) or by_side_values[4] < 0:
                raise LocalMarketRulesError("PERCENT_PRICE_BY_SIDE.avgPriceMins no es válido.")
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
                2, *market_lot_values, notional_type, notional_max,
                apply_min, apply_max, notional_avg, *by_side_values,
            )
            if existing is not None and tuple(existing[k] for k in (
                "symbol","quote_currency","base_asset","provider","source_reference","captured_at",
                "tick_size","min_price","max_price","step_size","min_quantity","max_quantity",
                "min_notional","percent_price_multiplier_up","percent_price_multiplier_down",
                "percent_price_avg_price_mins","filter_contract_version","market_lot_step_size",
                "market_lot_min_quantity","market_lot_max_quantity","notional_filter_type","notional_max",
                "notional_apply_min_to_market","notional_apply_max_to_market","notional_avg_price_mins",
                "percent_price_by_side_bid_multiplier_up","percent_price_by_side_bid_multiplier_down",
                "percent_price_by_side_ask_multiplier_up","percent_price_by_side_ask_multiplier_down",
                "percent_price_by_side_avg_price_mins")) == values:
                connection.commit()
                return dict(existing)
            version = 1 if existing is None else int(existing["version"]) + 1
            rule_id = str(uuid4())
            connection.execute(
                """INSERT INTO paper_local_market_rules
                (rule_id,symbol,quote_currency,base_asset,version,provider,source_reference,captured_at,
                 tick_size,min_price,max_price,step_size,min_quantity,max_quantity,min_notional,
                 percent_price_multiplier_up,percent_price_multiplier_down,percent_price_avg_price_mins,
                 filter_contract_version,market_lot_step_size,market_lot_min_quantity,market_lot_max_quantity,
                 notional_filter_type,notional_max,notional_apply_min_to_market,notional_apply_max_to_market,
                 notional_avg_price_mins,percent_price_by_side_bid_multiplier_up,
                 percent_price_by_side_bid_multiplier_down,percent_price_by_side_ask_multiplier_up,
                 percent_price_by_side_ask_multiplier_down,percent_price_by_side_avg_price_mins,
                 validation_status,status,created_at,approved_at,approved_by,approval_reason)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'PENDING','DRAFT',?,NULL,NULL,NULL)""",
                (rule_id, rule["symbol"], "USDT", rule["base_asset"], version, rule["provider"],
                 rule["source_reference"], rule["captured_at"], numeric["tick_size"], numeric["min_price"],
                 numeric["max_price"], numeric["step_size"], numeric["min_quantity"], numeric["max_quantity"],
                 numeric["min_notional"], percent_up, percent_down, percent_mins,
                 2, *market_lot_values, notional_type, notional_max,
                 apply_min, apply_max, notional_avg, *by_side_values, _utc_now()),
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
            if row.get("filter_contract_version") != 2:
                raise ValueError("legacy filter contract")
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
            market_lot = (row.get("market_lot_step_size"), row.get("market_lot_min_quantity"),
                          row.get("market_lot_max_quantity"))
            if any(value is not None for value in market_lot):
                if not all(value is not None for value in market_lot):
                    raise ValueError
                market_step, market_min, market_max = (Decimal(str(value)) for value in market_lot)
                if (any(not value.is_finite() for value in (market_step, market_min, market_max))
                        or market_step <= 0 or market_min <= 0 or market_max < market_min):
                    raise ValueError
            notional_type = row.get("notional_filter_type")
            apply_min, apply_max = row.get("notional_apply_min_to_market"), row.get("notional_apply_max_to_market")
            avg_minutes = row.get("notional_avg_price_mins")
            if (notional_type not in ("MIN_NOTIONAL", "NOTIONAL")
                    or isinstance(apply_min, bool) or apply_min not in (0, 1)
                    or isinstance(avg_minutes, bool) or not isinstance(avg_minutes, int) or avg_minutes < 0):
                raise ValueError
            if notional_type == "MIN_NOTIONAL":
                if apply_max is not None or row.get("notional_max") is not None:
                    raise ValueError
            else:
                if isinstance(apply_max, bool) or apply_max not in (0, 1):
                    raise ValueError
                maximum = Decimal(str(row["notional_max"]))
                if not maximum.is_finite() or maximum < values["min_notional"]:
                    raise ValueError
            by_side = (
                row.get("percent_price_by_side_bid_multiplier_up"),
                row.get("percent_price_by_side_bid_multiplier_down"),
                row.get("percent_price_by_side_ask_multiplier_up"),
                row.get("percent_price_by_side_ask_multiplier_down"),
                row.get("percent_price_by_side_avg_price_mins"),
            )
            if any(value is not None for value in by_side):
                if not all(value is not None for value in by_side):
                    raise ValueError
                multipliers = tuple(Decimal(str(value)) for value in by_side[:4])
                if any(not value.is_finite() or value <= 0 for value in multipliers):
                    raise ValueError
                if isinstance(by_side[4], bool) or not isinstance(by_side[4], int) or by_side[4] < 0:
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
