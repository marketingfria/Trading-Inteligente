"""Durable latest technical-analysis snapshot for Android PAPER.

Only validated indicator snapshots are stored. No recommendations, strategy
signals, risk approvals, orders, or execution state are accepted here.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import sqlite3
from typing import Any

from .android_database import connect_local_database

_SYMBOL = re.compile(r"^[A-Z0-9]{5,20}$")
_SUPPORTED_INTERVALS_MS = {
    "1m": 60_000, "3m": 180_000, "5m": 300_000,
    "15m": 900_000, "30m": 1_800_000,
    "1h": 3_600_000, "2h": 7_200_000, "4h": 14_400_000,
    "6h": 21_600_000, "8h": 28_800_000, "12h": 43_200_000,
    "1d": 86_400_000,
}
_FRESHNESS_GRACE_MS = 5_000


class TechnicalAnalysisStoreError(ValueError):
    """The technical-analysis snapshot is malformed or unsupported."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _validate_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(snapshot, dict) or snapshot.get("status") != "READY":
        raise TechnicalAnalysisStoreError("Solo se guardan análisis READY.")
    if snapshot.get("recommendation") is not None:
        raise TechnicalAnalysisStoreError("El análisis no puede incluir recomendaciones.")
    if snapshot.get("strategy_evaluation_enabled") is not False:
        raise TechnicalAnalysisStoreError("La evaluación de estrategia debe permanecer desactivada.")
    if snapshot.get("execution_authorized") is not False:
        raise TechnicalAnalysisStoreError("El análisis no puede autorizar ejecuciones.")
    symbol = snapshot.get("symbol")
    interval = snapshot.get("interval")
    if not isinstance(symbol, str) or _SYMBOL.fullmatch(symbol) is None:
        raise TechnicalAnalysisStoreError("Símbolo no válido.")
    if not isinstance(interval, str) or interval not in _SUPPORTED_INTERVALS_MS:
        raise TechnicalAnalysisStoreError("Intervalo no válido.")
    count = snapshot.get("bar_count")
    if isinstance(count, bool) or not isinstance(count, int) or not 34 <= count <= 500:
        raise TechnicalAnalysisStoreError("Cantidad de velas fuera del límite.")
    indicators = snapshot.get("indicators")
    required = ("rsi_14", "ema_12", "ema_26", "macd_12_26", "macd_signal_9", "macd_histogram")
    optional = ("ema_50", "ema_200", "atr_14", "di_plus_14", "di_minus_14", "dx_14", "adx_14", "bollinger_middle_20", "bollinger_upper_20_2", "bollinger_lower_20_2")
    if not isinstance(indicators, dict):
        raise TechnicalAnalysisStoreError("Faltan indicadores.")
    values: dict[str, str | None] = {}
    from decimal import Decimal, InvalidOperation
    for key in required + optional:
        raw = indicators.get(key)
        if key in optional and raw is None:
            values[key] = None
            continue
        if not isinstance(raw, str):
            raise TechnicalAnalysisStoreError(f"Indicador {key} no válido.")
        try:
            number = Decimal(raw)
        except InvalidOperation as exc:
            raise TechnicalAnalysisStoreError(f"Indicador {key} no válido.") from exc
        if not number.is_finite():
            raise TechnicalAnalysisStoreError(f"Indicador {key} no finito.")
        if key == "atr_14" and number < 0:
            raise TechnicalAnalysisStoreError("ATR no puede ser negativo.")
        if key in {"di_plus_14", "di_minus_14", "dx_14", "adx_14"} and not 0 <= number <= 100:
            raise TechnicalAnalysisStoreError(f"{key} debe estar entre 0 y 100.")
        values[key] = format(number, "f")
    if Decimal(values["rsi_14"]) < 0 or Decimal(values["rsi_14"]) > 100:
        raise TechnicalAnalysisStoreError("RSI fuera de rango.")
    bands = (
        values["bollinger_lower_20_2"],
        values["bollinger_middle_20"],
        values["bollinger_upper_20_2"],
    )
    if any(value is not None for value in bands):
        if any(value is None for value in bands):
            raise TechnicalAnalysisStoreError("Las tres bandas Bollinger deben estar presentes o ausentes.")
        lower, middle, upper = (Decimal(value) for value in bands)
        if not (lower <= middle <= upper):
            raise TechnicalAnalysisStoreError("Las bandas Bollinger deben cumplir inferior <= central <= superior.")
    last_close = snapshot.get("last_close")
    try:
        close = Decimal(last_close)
    except (InvalidOperation, TypeError) as exc:
        raise TechnicalAnalysisStoreError("Último cierre no válido.") from exc
    if not close.is_finite() or close <= 0:
        raise TechnicalAnalysisStoreError("Último cierre debe ser positivo y finito.")
    last_closed_at = snapshot.get("last_closed_at")
    if not isinstance(last_closed_at, str) or not last_closed_at:
        raise TechnicalAnalysisStoreError("Falta el cierre de la última vela.")
    try:
        parsed = datetime.fromisoformat(last_closed_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise TechnicalAnalysisStoreError("Fecha de cierre no válida.") from exc
    if parsed.tzinfo is None:
        raise TechnicalAnalysisStoreError("Fecha de cierre sin zona horaria.")
    return {
        "provider": "BINANCE_SPOT",
        "symbol": symbol,
        "interval": interval,
        "status": "READY",
        "bar_count": count,
        "last_closed_at": parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "last_close": format(close, "f"),
        **values,
        "calculated_at": _utc_now(),
    }


class SQLiteTechnicalAnalysisStore:
    """Stores the latest indicator snapshot per provider/symbol/interval."""

    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)

    def save(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        item = _validate_snapshot(snapshot)
        connection = connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT INTO market_analysis_latest (
                    provider, symbol, interval, status, bar_count, last_closed_at,
                    last_close, rsi_14, ema_12, ema_26, macd_12_26,
                    macd_signal_9, macd_histogram, ema_50, ema_200, atr_14,
                    di_plus_14, di_minus_14, dx_14, adx_14,
                    bollinger_middle_20, bollinger_upper_20_2, bollinger_lower_20_2, calculated_at
                ) VALUES (
                    :provider, :symbol, :interval, :status, :bar_count, :last_closed_at,
                    :last_close, :rsi_14, :ema_12, :ema_26, :macd_12_26,
                    :macd_signal_9, :macd_histogram, :ema_50, :ema_200, :atr_14,
                    :di_plus_14, :di_minus_14, :dx_14, :adx_14,
                    :bollinger_middle_20, :bollinger_upper_20_2, :bollinger_lower_20_2, :calculated_at
                )
                ON CONFLICT(provider, symbol, interval) DO UPDATE SET
                    status=excluded.status, bar_count=excluded.bar_count,
                    last_closed_at=excluded.last_closed_at, last_close=excluded.last_close,
                    rsi_14=excluded.rsi_14, ema_12=excluded.ema_12, ema_26=excluded.ema_26,
                    macd_12_26=excluded.macd_12_26, macd_signal_9=excluded.macd_signal_9,
                    macd_histogram=excluded.macd_histogram, ema_50=excluded.ema_50,
                    ema_200=excluded.ema_200, atr_14=excluded.atr_14,
                    di_plus_14=excluded.di_plus_14, di_minus_14=excluded.di_minus_14,
                    dx_14=excluded.dx_14, adx_14=excluded.adx_14,
                    bollinger_middle_20=excluded.bollinger_middle_20,
                    bollinger_upper_20_2=excluded.bollinger_upper_20_2,
                    bollinger_lower_20_2=excluded.bollinger_lower_20_2,
                    calculated_at=excluded.calculated_at
                WHERE excluded.last_closed_at > market_analysis_latest.last_closed_at""",
                item,
            )
            connection.commit()
            return self.snapshot(item["symbol"], item["interval"], connection=connection)
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def snapshot(
        self, symbol: str, interval: str, *, connection: sqlite3.Connection | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        if not isinstance(symbol, str) or _SYMBOL.fullmatch(symbol) is None:
            raise TechnicalAnalysisStoreError("Símbolo no válido.")
        if not isinstance(interval, str) or interval not in _SUPPORTED_INTERVALS_MS:
            raise TechnicalAnalysisStoreError("Intervalo no válido.")
        owns_connection = connection is None
        db = connection or connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            row = db.execute(
                """SELECT provider, symbol, interval, status, bar_count, last_closed_at,
                          last_close, rsi_14, ema_12, ema_26, macd_12_26,
                          macd_signal_9, macd_histogram, ema_50, ema_200, atr_14,
                          di_plus_14, di_minus_14, dx_14, adx_14,
                          bollinger_middle_20, bollinger_upper_20_2, bollinger_lower_20_2, calculated_at
                   FROM market_analysis_latest
                   WHERE provider='BINANCE_SPOT' AND symbol=? AND interval=?""",
                (symbol, interval),
            ).fetchone()
            if row is None:
                return None
            result = dict(row)
            result["indicators"] = {
                key: result.pop(key)
                for key in (
                    "rsi_14", "ema_12", "ema_26", "macd_12_26", "macd_signal_9",
                    "macd_histogram", "ema_50", "ema_200", "atr_14",
                    "di_plus_14", "di_minus_14", "dx_14", "adx_14",
                    "bollinger_middle_20", "bollinger_upper_20_2", "bollinger_lower_20_2",
                )
            }
            current_time = now or datetime.now(timezone.utc)
            if current_time.tzinfo is None or current_time.utcoffset() is None:
                raise TechnicalAnalysisStoreError("La hora de lectura debe incluir zona horaria.")
            current_time = current_time.astimezone(timezone.utc)
            closed_at = datetime.fromisoformat(result["last_closed_at"].replace("Z", "+00:00"))
            age_ms = int((current_time - closed_at).total_seconds() * 1000)
            interval_ms = _SUPPORTED_INTERVALS_MS[interval]
            freshness_limit_ms = (2 * interval_ms) + _FRESHNESS_GRACE_MS
            freshness_status = (
                "FRESH" if 0 <= age_ms <= freshness_limit_ms else "STALE"
            )
            result.update({
                "age_ms": age_ms,
                "freshness_status": freshness_status,
                "freshness_limit_ms": freshness_limit_ms,
                "recommendation": None,
                "strategy_evaluation_enabled": False,
                "execution_authorized": False,
                "message": (
                    "Último análisis local; no es una señal de compra o venta."
                    if freshness_status == "FRESH"
                    else "El análisis guardado está desactualizado; actualiza las velas antes de usarlo."
                ),
            })
            return result
        finally:
            if owns_connection:
                db.close()
