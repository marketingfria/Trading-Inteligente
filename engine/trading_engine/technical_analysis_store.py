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

from .android_database import connect_local_database, connect_local_database_readonly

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
    optional = ("ema_50", "ema_200", "atr_14", "di_plus_14", "di_minus_14", "dx_14", "adx_14", "bollinger_middle_20", "bollinger_upper_20_2", "bollinger_lower_20_2", "volume_base_last", "volume_base_sma20_previous", "relative_volume20", "range_high20", "range_low20", "atr_percent", "bollinger_bandwidth_percent")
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
        if key in {"atr_14", "volume_base_last", "volume_base_sma20_previous", "relative_volume20", "range_high20", "range_low20"} and number < 0:
            raise TechnicalAnalysisStoreError(f"{key} no puede ser negativo.")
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
    for key in ("atr_percent", "bollinger_bandwidth_percent"):
        if values[key] is not None and Decimal(values[key]) < 0:
            raise TechnicalAnalysisStoreError(f"{key} no puede ser negativo.")
    structure = indicators.get("directional_structure")
    pressure = indicators.get("directional_pressure")
    if structure is not None and structure not in {"UP", "DOWN", "MIXED", "UNAVAILABLE"}:
        raise TechnicalAnalysisStoreError("Estructura direccional no válida.")
    if pressure is not None and pressure not in {"UP", "DOWN", "NEUTRAL", "UNAVAILABLE"}:
        raise TechnicalAnalysisStoreError("Presión direccional no válida.")
    volume_status = indicators.get("volume_status")
    if volume_status is not None and volume_status not in {"READY", "INSUFFICIENT_HISTORY", "NO_BASELINE_VOLUME"}:
        raise TechnicalAnalysisStoreError("Estado de volumen no válido.")
    range_position = indicators.get("range_position")
    if range_position is not None and range_position not in {
        "INSIDE_PRIOR_RANGE", "CLOSE_ABOVE_PRIOR_RANGE",
        "CLOSE_BELOW_PRIOR_RANGE", "INSUFFICIENT_HISTORY",
    }:
        raise TechnicalAnalysisStoreError("Posición de rango no válida.")
    baseline = values["volume_base_sma20_previous"]
    relative = values["relative_volume20"]
    current_volume = values["volume_base_last"]
    if volume_status == "READY" and (baseline is None or Decimal(baseline) <= 0 or relative is None or current_volume is None):
        raise TechnicalAnalysisStoreError("El volumen READY requiere baseline y ratio.")
    if volume_status == "NO_BASELINE_VOLUME" and (baseline is None or Decimal(baseline) != 0 or relative is not None):
        raise TechnicalAnalysisStoreError("NO_BASELINE_VOLUME requiere baseline cero y ratio NULL.")
    if volume_status == "INSUFFICIENT_HISTORY" and any(values[key] is not None for key in ("volume_base_last", "volume_base_sma20_previous", "relative_volume20")):
        raise TechnicalAnalysisStoreError("El volumen insuficiente no debe contener métricas.")
    range_high = values["range_high20"]
    range_low = values["range_low20"]
    if range_position == "INSUFFICIENT_HISTORY":
        if range_high is not None or range_low is not None:
            raise TechnicalAnalysisStoreError("El rango insuficiente no debe contener extremos.")
    elif range_position is not None:
        if range_high is None or range_low is None or Decimal(range_high) < Decimal(range_low):
            raise TechnicalAnalysisStoreError("Los extremos del rango previo no son válidos.")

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
        "volume_status": volume_status,
        "range_position": range_position,
        "directional_structure": structure,
        "directional_pressure": pressure,
        "calculated_at": _utc_now(),
    }


class SQLiteTechnicalAnalysisStore:
    """Stores the latest indicator snapshot per provider/symbol/interval."""

    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)

    def save(
        self, snapshot: dict[str, Any], *, task_id: str | None = None,
        connection: sqlite3.Connection | None = None,
    ) -> dict[str, Any]:
        item = _validate_snapshot(snapshot)
        if task_id is not None and (not isinstance(task_id, str) or not task_id.strip() or len(task_id) > 128):
            raise TechnicalAnalysisStoreError("Identificador de tarea no válido.")
        owns_connection = connection is None
        connection = connection or connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            if owns_connection:
                connection.execute("BEGIN IMMEDIATE")
            item["task_id"] = task_id
            connection.execute(
                """INSERT INTO market_analysis_latest (
                    provider, symbol, interval, status, bar_count, last_closed_at,
                    last_close, rsi_14, ema_12, ema_26, macd_12_26,
                    macd_signal_9, macd_histogram, ema_50, ema_200, atr_14,
                    di_plus_14, di_minus_14, dx_14, adx_14,
                    bollinger_middle_20, bollinger_upper_20_2, bollinger_lower_20_2,
                    volume_base_last, volume_base_sma20_previous, relative_volume20,
                    volume_status, range_high20, range_low20, range_position,
                    atr_percent, bollinger_bandwidth_percent, directional_structure,
                    directional_pressure, calculated_at, task_id
                ) VALUES (
                    :provider, :symbol, :interval, :status, :bar_count, :last_closed_at,
                    :last_close, :rsi_14, :ema_12, :ema_26, :macd_12_26,
                    :macd_signal_9, :macd_histogram, :ema_50, :ema_200, :atr_14,
                    :di_plus_14, :di_minus_14, :dx_14, :adx_14,
                    :bollinger_middle_20, :bollinger_upper_20_2, :bollinger_lower_20_2,
                    :volume_base_last, :volume_base_sma20_previous, :relative_volume20,
                    :volume_status, :range_high20, :range_low20, :range_position,
                    :atr_percent, :bollinger_bandwidth_percent, :directional_structure,
                    :directional_pressure, :calculated_at, :task_id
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
                    volume_base_last=excluded.volume_base_last,
                    volume_base_sma20_previous=excluded.volume_base_sma20_previous,
                    relative_volume20=excluded.relative_volume20,
                    volume_status=excluded.volume_status,
                    range_high20=excluded.range_high20,
                    range_low20=excluded.range_low20,
                    range_position=excluded.range_position,
                    atr_percent=excluded.atr_percent,
                    bollinger_bandwidth_percent=excluded.bollinger_bandwidth_percent,
                    directional_structure=excluded.directional_structure,
                    directional_pressure=excluded.directional_pressure,
                    calculated_at=excluded.calculated_at,
                    capture_id=NULL, captured_at=NULL, task_id=excluded.task_id
                WHERE excluded.last_closed_at > market_analysis_latest.last_closed_at""",
                item,
            )
            if owns_connection:
                connection.commit()
            return self.snapshot(item["symbol"], item["interval"], connection=connection)
        except Exception:
            if owns_connection and connection.in_transaction:
                connection.rollback()
            raise
        finally:
            if owns_connection:
                connection.close()


    def save_batch(
        self,
        snapshots: tuple[dict[str, Any], ...] | list[dict[str, Any]],
        *,
        capture_id: str,
        captured_at: str,
        task_id: str | None = None,
        connection: sqlite3.Connection | None = None,
    ) -> tuple[dict[str, Any], ...]:
        """Atomically persist a coherent five-timeframe capture or persist nothing."""
        from datetime import datetime
        if not isinstance(capture_id, str) or not capture_id.strip() or len(capture_id) > 128:
            raise TechnicalAnalysisStoreError("Identificador de captura no válido.")
        if not isinstance(captured_at, str):
            raise TechnicalAnalysisStoreError("La fecha de captura del servidor no es válida.")
        try:
            parsed_capture = datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise TechnicalAnalysisStoreError("La fecha de captura del servidor no es válida.") from exc
        if parsed_capture.tzinfo is None or parsed_capture.utcoffset() is None:
            raise TechnicalAnalysisStoreError("La fecha de captura debe incluir zona horaria.")
        normalized_capture = (
            parsed_capture.astimezone(timezone.utc)
            .isoformat(timespec="microseconds").replace("+00:00", "Z")
        )
        if not isinstance(snapshots, (tuple, list)) or len(snapshots) != 5:
            raise TechnicalAnalysisStoreError("El lote debe contener exactamente 1m, 5m, 15m, 1h y 4h.")
        capture_id = capture_id.strip()
        if task_id is not None and (not isinstance(task_id, str) or not task_id.strip() or len(task_id) > 128):
            raise TechnicalAnalysisStoreError("Identificador de tarea no válido.")
        items = [_validate_snapshot(item) for item in snapshots]
        if any(
            datetime.fromisoformat(item["last_closed_at"].replace("Z", "+00:00"))
            > parsed_capture.astimezone(timezone.utc)
            for item in items
        ):
            raise TechnicalAnalysisStoreError("Una vela no puede cerrar después de la captura del servidor.")
        expected = {"1m", "5m", "15m", "1h", "4h"}
        if {item["interval"] for item in items} != expected:
            raise TechnicalAnalysisStoreError("El lote debe contener intervalos únicos 1m, 5m, 15m, 1h y 4h.")
        symbols = {item["symbol"] for item in items}
        if len(symbols) != 1:
            raise TechnicalAnalysisStoreError("Todos los intervalos deben pertenecer al mismo símbolo.")
        items.sort(key=lambda item: ("1m", "5m", "15m", "1h", "4h").index(item["interval"]))

        owns_connection = connection is None
        connection = connection or connect_local_database(self.database_path, timeout_seconds=15.0)
        try:
            if owns_connection:
                connection.execute("BEGIN IMMEDIATE")
            # Check every interval before writing any of them. A single stale member
            # invalidates the entire capture, avoiding mixed-generation rows.
            for item in items:
                existing = connection.execute(
                    """SELECT * FROM market_analysis_latest
                       WHERE provider='BINANCE_SPOT' AND symbol=? AND interval=?""",
                    (item["symbol"], item["interval"]),
                ).fetchone()
                if existing is not None:
                    previous_close = existing["last_closed_at"]
                    if item["last_closed_at"] < previous_close:
                        raise TechnicalAnalysisStoreError(
                            f"El lote es antiguo para {item['interval']}; no se guardó ningún intervalo."
                        )
                    if item["last_closed_at"] == previous_close:
                        comparable_fields = (
                            "provider", "symbol", "interval", "status", "bar_count",
                            "last_closed_at", "last_close", "rsi_14", "ema_12", "ema_26",
                            "macd_12_26", "macd_signal_9", "macd_histogram", "ema_50",
                            "ema_200", "atr_14", "di_plus_14", "di_minus_14", "dx_14",
                            "adx_14", "bollinger_middle_20", "bollinger_upper_20_2",
                            "bollinger_lower_20_2", "volume_base_last",
                            "volume_base_sma20_previous", "relative_volume20",
                            "volume_status", "range_high20", "range_low20",
                            "range_position", "atr_percent", "bollinger_bandwidth_percent",
                            "directional_structure", "directional_pressure",
                        )
                        if any(existing[field] != item[field] for field in comparable_fields):
                            raise TechnicalAnalysisStoreError(
                                f"La vela repetida de {item['interval']} contiene valores distintos; no se guardó ningún intervalo."
                            )

            for item in items:
                item = {**item, "capture_id": capture_id, "captured_at": normalized_capture, "task_id": task_id}
                connection.execute(
                    """INSERT INTO market_analysis_latest (
                        provider, symbol, interval, status, bar_count, last_closed_at,
                        last_close, rsi_14, ema_12, ema_26, macd_12_26,
                        macd_signal_9, macd_histogram, ema_50, ema_200, atr_14,
                        di_plus_14, di_minus_14, dx_14, adx_14,
                        bollinger_middle_20, bollinger_upper_20_2, bollinger_lower_20_2,
                        volume_base_last, volume_base_sma20_previous, relative_volume20,
                        volume_status, range_high20, range_low20, range_position,
                        atr_percent, bollinger_bandwidth_percent, directional_structure,
                        directional_pressure, calculated_at, capture_id, captured_at, task_id
                    ) VALUES (
                        :provider, :symbol, :interval, :status, :bar_count, :last_closed_at,
                        :last_close, :rsi_14, :ema_12, :ema_26, :macd_12_26,
                        :macd_signal_9, :macd_histogram, :ema_50, :ema_200, :atr_14,
                        :di_plus_14, :di_minus_14, :dx_14, :adx_14,
                        :bollinger_middle_20, :bollinger_upper_20_2, :bollinger_lower_20_2,
                        :volume_base_last, :volume_base_sma20_previous, :relative_volume20,
                        :volume_status, :range_high20, :range_low20, :range_position,
                        :atr_percent, :bollinger_bandwidth_percent, :directional_structure,
                        :directional_pressure, :calculated_at, :capture_id, :captured_at, :task_id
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
                        volume_base_last=excluded.volume_base_last,
                        volume_base_sma20_previous=excluded.volume_base_sma20_previous,
                        relative_volume20=excluded.relative_volume20,
                        volume_status=excluded.volume_status,
                        range_high20=excluded.range_high20,
                        range_low20=excluded.range_low20,
                        range_position=excluded.range_position,
                        atr_percent=excluded.atr_percent,
                        bollinger_bandwidth_percent=excluded.bollinger_bandwidth_percent,
                        directional_structure=excluded.directional_structure,
                        directional_pressure=excluded.directional_pressure,
                        calculated_at=excluded.calculated_at,
                        capture_id=excluded.capture_id, captured_at=excluded.captured_at,
                        task_id=excluded.task_id
                    WHERE excluded.last_closed_at >= market_analysis_latest.last_closed_at""",
                    item,
                )
            if owns_connection:
                connection.commit()
            return tuple(
                self.snapshot(items[0]["symbol"], interval, connection=connection)
                for interval in ("1m", "5m", "15m", "1h", "4h")
            )
        except Exception:
            if owns_connection and connection.in_transaction:
                connection.rollback()
            raise
        finally:
            if owns_connection:
                connection.close()

    def snapshot_batch(
        self, symbol: str, *, now: datetime | None = None,
        connection: sqlite3.Connection | None = None,
    ) -> dict[str, Any]:
        """Read all five coordinated timeframes in one read-only transaction."""
        if not isinstance(symbol, str) or _SYMBOL.fullmatch(symbol) is None:
            raise TechnicalAnalysisStoreError("Símbolo no válido.")
        if connection is None and not Path(self.database_path).is_file():
            return {
                "symbol": symbol,
                "status": "INCOMPLETE",
                "capture_id": None,
                "captured_at": None,
                "intervals": (None, None, None, None, None),
                "missing_intervals": ("1m", "5m", "15m", "1h", "4h"),
                "stale_intervals": (),
                "uncorrelated_intervals": (),
            }
        owns_connection = connection is None
        db = (
            connect_local_database_readonly(self.database_path, timeout_seconds=15.0)
            if owns_connection else connection
        )
        started_transaction = False
        try:
            if not db.in_transaction:
                db.execute("BEGIN")
                started_transaction = True
            intervals = ("1m", "5m", "15m", "1h", "4h")
            results = tuple(
                self.snapshot(symbol, interval, connection=db, now=now)
                for interval in intervals
            )
            present = tuple(item for item in results if item is not None)
            missing = tuple(interval for interval, item in zip(intervals, results) if item is None)
            capture_id = None
            captured_at = None
            identity_mismatch = False
            if present:
                capture_ids = {item.get("capture_id") for item in present}
                captured_times = {item.get("captured_at") for item in present}
                identity_mismatch = len(capture_ids) != 1 or len(captured_times) != 1
                if not identity_mismatch:
                    capture_id = next(iter(capture_ids))
                    captured_at = next(iter(captured_times))
                    if (capture_id is None) != (captured_at is None):
                        raise TechnicalAnalysisStoreError(
                            "La identidad de captura coordinada está incompleta."
                        )
                    if capture_id is not None:
                        if (
                            not isinstance(capture_id, str) or not capture_id.strip()
                            or len(capture_id) > 128 or not isinstance(captured_at, str)
                        ):
                            raise TechnicalAnalysisStoreError(
                                "La identidad de captura coordinada está dañada."
                            )
                        try:
                            parsed = datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
                        except ValueError as exc:
                            raise TechnicalAnalysisStoreError(
                                "La fecha de captura coordinada está dañada."
                            ) from exc
                        if parsed.tzinfo is None or parsed.utcoffset() is None:
                            raise TechnicalAnalysisStoreError(
                                "La fecha de captura coordinada no incluye zona horaria."
                            )
            uncorrelated = tuple(
                item["interval"] for item in present
                if identity_mismatch or item.get("capture_id") is None
            )
            stale = tuple(
                item["interval"] for item in present
                if item["freshness_status"] != "FRESH"
            )
            status = (
                "READY" if not missing and not stale and not uncorrelated
                else "INCOMPLETE"
            )
            if started_transaction:
                db.commit()
            return {
                "symbol": symbol,
                "status": status,
                "capture_id": capture_id,
                "captured_at": captured_at,
                "intervals": results,
                "missing_intervals": missing,
                "stale_intervals": stale,
                "uncorrelated_intervals": uncorrelated,
            }
        except Exception:
            if started_transaction and db.in_transaction:
                db.rollback()
            raise
        finally:
            if owns_connection:
                db.close()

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
                          bollinger_middle_20, bollinger_upper_20_2, bollinger_lower_20_2,
                          volume_base_last, volume_base_sma20_previous, relative_volume20,
                          volume_status, range_high20, range_low20, range_position,
                          atr_percent, bollinger_bandwidth_percent,
                          directional_structure, directional_pressure, calculated_at, capture_id, captured_at, task_id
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
                    "volume_base_last", "volume_base_sma20_previous", "relative_volume20",
                    "range_high20", "range_low20", "atr_percent",
                    "bollinger_bandwidth_percent",
                )
            }
            result["indicators"]["volume_status"] = result.pop("volume_status")
            result["indicators"]["range_position"] = result.pop("range_position")
            result["indicators"]["directional_structure"] = result.pop("directional_structure")
            result["indicators"]["directional_pressure"] = result.pop("directional_pressure")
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
