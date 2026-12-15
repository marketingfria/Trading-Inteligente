"""Read-only public Binance Spot OHLCV acquisition for Android PAPER analysis.

Uses the public market-data REST API only. No credentials, account endpoints,
orders, persistence mutations, strategy signals, or execution permissions.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .binance_klines_pagination import build_binance_klines_params
from .binance_ohlcv_ingestion import (
    BINANCE_SPOT_SOURCE,
    BinanceOHLCVIngestionError,
    _INTERVAL_DURATION,
    _decimal_string,
    _timestamp_ms,
    _trade_count,
)
from .ohlcv import OHLCVBar, ValidatedDataset, validate_ohlcv_dataset

_BASE_URL = "https://data-api.binance.vision"
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_INTERVAL_MS = {
    key: int(duration.total_seconds() * 1000)
    for key, duration in _INTERVAL_DURATION.items()
}


class PublicOHLCVError(ValueError):
    """Public historical market data could not be fetched or validated."""


def _reject_json_float(value: str):
    raise PublicOHLCVError("El payload contiene números JSON float.")


def _reject_json_constant(value: str):
    raise PublicOHLCVError("El payload contiene constantes JSON no válidas.")


def _get_json(path: str, params: dict[str, str | int] | None = None) -> bytes:
    query = "?" + urlencode(params) if params else ""
    request = Request(
        _BASE_URL + path + query,
        headers={"Accept": "application/json", "User-Agent": "TradingInteligente-Android-PAPER/1"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=8) as response:
            if response.status != 200:
                raise PublicOHLCVError("El proveedor público devolvió un estado no válido.")
            payload = response.read(_MAX_RESPONSE_BYTES + 1)
    except PublicOHLCVError:
        raise
    except Exception as exc:
        raise PublicOHLCVError("No se pudo consultar el mercado público.") from exc
    if not payload or len(payload) > _MAX_RESPONSE_BYTES:
        raise PublicOHLCVError("La respuesta pública está vacía o supera el tamaño permitido.")
    return payload


def parse_binance_spot_klines(
    raw_payload: bytes,
    *,
    symbol: str,
    interval: str,
    requested_start: datetime,
    requested_end: datetime,
    captured_at: datetime,
) -> ValidatedDataset:
    """Parse and strictly validate a bounded public REST klines response."""
    if not isinstance(raw_payload, bytes) or not raw_payload or len(raw_payload) > _MAX_RESPONSE_BYTES:
        raise PublicOHLCVError("El payload bruto no cumple el tamaño permitido.")
    if not isinstance(captured_at, datetime) or captured_at.tzinfo is None or captured_at.utcoffset() != timedelta(0):
        raise PublicOHLCVError("captured_at debe estar expresado en UTC.")
    if not isinstance(symbol, str) or symbol != symbol.upper():
        raise PublicOHLCVError("El símbolo debe estar normalizado en mayúsculas.")
    duration = _INTERVAL_DURATION.get(interval)
    if duration is None:
        raise PublicOHLCVError("Intervalo no admitido.")

    try:
        rows = json.loads(
            raw_payload.decode("utf-8"),
            parse_float=_reject_json_float,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PublicOHLCVError("El payload no contiene JSON UTF-8 válido.") from exc
    if not isinstance(rows, list) or not rows or len(rows) > 1000:
        raise PublicOHLCVError("La respuesta debe contener entre 1 y 1000 velas.")

    bars: list[OHLCVBar] = []
    for index, row in enumerate(rows):
        if not isinstance(row, list) or len(row) != 12:
            raise PublicOHLCVError("Una vela no cumple el esquema REST de 12 campos.")
        try:
            open_time = _timestamp_ms(row[0], f"klines[{index}].open_time")
            close_time = _timestamp_ms(row[6], f"klines[{index}].close_time")
            if close_time != open_time + duration - timedelta(milliseconds=1):
                raise PublicOHLCVError("Una vela no respeta el cierre exacto del intervalo.")
            if close_time >= captured_at:
                raise PublicOHLCVError("La respuesta contiene una vela todavía abierta.")
            open_price = _decimal_string(row[1], "open")
            high_price = _decimal_string(row[2], "high")
            low_price = _decimal_string(row[3], "low")
            close_price = _decimal_string(row[4], "close")
            volume = _decimal_string(row[5], "volume", allow_zero=True)
            _decimal_string(row[7], "quote_asset_volume", allow_zero=True)
            _trade_count(row[8])
            _decimal_string(row[9], "taker_buy_base_volume", allow_zero=True)
            _decimal_string(row[10], "taker_buy_quote_volume", allow_zero=True)
            if not isinstance(row[11], str):
                raise PublicOHLCVError("Campo ignore de Binance no válido.")
            bars.append(OHLCVBar(
                symbol=symbol,
                interval=interval,
                open_time=open_time,
                close_time=close_time,
                open=open_price,
                high=high_price,
                low=low_price,
                close=close_price,
                volume=volume,
                source=BINANCE_SPOT_SOURCE,
                ingested_at=captured_at,
                is_closed=True,
            ))
        except PublicOHLCVError:
            raise
        except (BinanceOHLCVIngestionError, TypeError, ValueError) as exc:
            raise PublicOHLCVError("Una vela contiene datos no válidos.") from exc

    try:
        return validate_ohlcv_dataset(
            bars,
            requested_start=requested_start,
            requested_end=requested_end,
            captured_at=captured_at,
            allow_gaps=False,
        )
    except Exception as exc:
        raise PublicOHLCVError("El conjunto OHLCV no superó la validación temporal.") from exc



def fetch_public_ohlcv_session(symbol: str = "BTCUSDT") -> ValidatedDataset:
    """Fetch and validate every closed 1-minute candle in the current UTC session.

    The server clock is sampled once. Each page must contain exactly the number
    of expected candles; no partial session is returned if any page is missing,
    duplicated, delayed, or invalid.
    """
    if not isinstance(symbol, str) or not symbol.isascii() or not symbol.isalnum() or symbol != symbol.upper() or not 5 <= len(symbol) <= 20:
        raise PublicOHLCVError("Símbolo Binance Spot no válido.")

    try:
        time_payload = json.loads(_get_json("/api/v3/time").decode("utf-8"))
        server_ms = time_payload.get("serverTime") if isinstance(time_payload, dict) else None
        captured_at = _timestamp_ms(server_ms, "serverTime")
        interval_ms = _INTERVAL_MS["1m"]
        session_end_ms = (server_ms // interval_ms) * interval_ms
        session_end = _timestamp_ms(session_end_ms, "session_end")
        session_start = session_end.replace(hour=0, minute=0, second=0, microsecond=0)
        if session_end <= session_start:
            raise PublicOHLCVError("La sesión UTC todavía no contiene velas cerradas.")

        session_start_ms = session_end_ms - (session_end.hour * 60 + session_end.minute) * interval_ms
        expected_total = (session_end_ms - session_start_ms) // interval_ms
        # The current UTC session never contains its still-open 23:59 candle.
        if expected_total <= 0 or expected_total > 1439:
            raise PublicOHLCVError("La cantidad esperada de velas de sesión no es válida.")

        bars: list[OHLCVBar] = []
        cursor = session_start
        page_count = 0
        while cursor < session_end:
            remaining = int((session_end - cursor).total_seconds() * 1000) // interval_ms
            requested_count = min(1000, remaining)
            page_end = cursor + timedelta(minutes=requested_count)
            params = build_binance_klines_params(
                symbol=symbol,
                interval="1m",
                cursor=cursor,
                requested_end=page_end,
                limit=requested_count,
            )
            payload = _get_json("/api/v3/klines", params)
            page = parse_binance_spot_klines(
                payload,
                symbol=symbol,
                interval="1m",
                requested_start=cursor,
                requested_end=page_end,
                captured_at=captured_at,
            )
            if len(page.bars) != requested_count:
                raise PublicOHLCVError("Una página no contiene todas las velas esperadas de la sesión.")
            expected_open = cursor
            for bar in page.bars:
                if bar.open_time != expected_open:
                    raise PublicOHLCVError("La sesión contiene velas ausentes, duplicadas o fuera de orden.")
                expected_open += timedelta(minutes=1)
            if expected_open != page_end:
                raise PublicOHLCVError("La página no cubre por completo su rango solicitado.")
            bars.extend(page.bars)
            page_count += 1
            if page_count > 2:
                raise PublicOHLCVError("La sesión excede el máximo seguro de páginas.")
            next_cursor = (
                page.bars[-1].open_time + timedelta(minutes=1)
                if page.bars else None
            )
            if next_cursor is None or next_cursor <= cursor:
                raise PublicOHLCVError("La paginación no avanzó.")
            cursor = next_cursor

        if cursor != session_end or len(bars) != expected_total:
            raise PublicOHLCVError("La sesión UTC está incompleta.")
        try:
            return validate_ohlcv_dataset(
                bars,
                requested_start=session_start,
                requested_end=session_end,
                captured_at=captured_at,
                allow_gaps=False,
            )
        except Exception as exc:
            raise PublicOHLCVError("La sesión completa no superó la validación temporal.") from exc
    except PublicOHLCVError:
        raise
    except Exception as exc:
        raise PublicOHLCVError("No se pudo adquirir y validar la sesión OHLCV UTC completa.") from exc


def fetch_public_ohlcv(
    symbol: str = "BTCUSDT",
    interval: str = "1m",
    limit: int = 100,
) -> ValidatedDataset:
    """Fetch a bounded window of fully closed public candles using exchange time."""
    if not isinstance(symbol, str) or not symbol.isascii() or not symbol.isalnum() or symbol != symbol.upper() or not 5 <= len(symbol) <= 20:
        raise PublicOHLCVError("Símbolo Binance Spot no válido.")
    if interval not in _INTERVAL_MS:
        raise PublicOHLCVError("Intervalo no admitido.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 34 <= limit <= 500:
        raise PublicOHLCVError("La cantidad de velas debe estar entre 34 y 500.")

    try:
        time_payload = json.loads(_get_json("/api/v3/time").decode("utf-8"))
        server_ms = time_payload.get("serverTime") if isinstance(time_payload, dict) else None
        captured_at = _timestamp_ms(server_ms, "serverTime")
        interval_ms = _INTERVAL_MS[interval]
        end_ms = (server_ms // interval_ms) * interval_ms
        requested_end = _timestamp_ms(end_ms, "requested_end")
        requested_start = requested_end - timedelta(milliseconds=interval_ms * limit)
        params = build_binance_klines_params(
            symbol=symbol,
            interval=interval,
            cursor=requested_start,
            requested_end=requested_end,
            limit=limit,
        )
        payload = _get_json("/api/v3/klines", params)
        return parse_binance_spot_klines(
            payload,
            symbol=symbol,
            interval=interval,
            requested_start=requested_start,
            requested_end=requested_end,
            captured_at=captured_at,
        )
    except PublicOHLCVError:
        raise
    except Exception as exc:
        raise PublicOHLCVError("No se pudo validar el historial público de velas.") from exc


def fetch_public_ohlcv_multi_interval(
    symbol: str = "BTCUSDT",
    *,
    intervals: tuple[str, ...] = ("1m", "5m", "15m", "1h", "4h"),
    limit: int = 500,
) -> tuple[ValidatedDataset, ...]:
    """Acquire a complete 1m/5m/15m/1h/4h batch using one shared Binance server time.

    Each interval is downloaded and validated independently against its own
    aligned closed-candle boundary. The tuple is returned only after every
    requested interval has passed; failures never expose a partial batch.
    """
    from .coordinated_market_history import (
        build_coordinated_ohlcv_windows,
    )

    if (
        not isinstance(symbol, str)
        or not symbol.isascii()
        or not symbol.isalnum()
        or symbol != symbol.upper()
        or not 5 <= len(symbol) <= 20
    ):
        raise PublicOHLCVError("Símbolo Binance Spot no válido.")

    # Reject the complete request contract before making even the clock request.
    # This keeps malformed caller input strictly offline.
    if (
        not isinstance(intervals, tuple)
        or not intervals
        or any(not isinstance(item, str) or item not in {"1m", "5m", "15m", "1h", "4h"} for item in intervals)
        or len(set(intervals)) != len(intervals)
    ):
        raise PublicOHLCVError("Los intervalos deben ser únicos y pertenecer a 1m, 5m, 15m, 1h o 4h.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 34 <= limit <= 500:
        raise PublicOHLCVError("La ventana debe contener entre 34 y 500 velas.")

    try:
        time_payload = json.loads(_get_json("/api/v3/time").decode("utf-8"))
        server_ms = time_payload.get("serverTime") if isinstance(time_payload, dict) else None
        # The existing timestamp validator rejects booleans, strings and invalid ranges.
        captured_at = _timestamp_ms(server_ms, "serverTime")
        windows = build_coordinated_ohlcv_windows(
            server_ms,
            intervals=intervals,
            limit=limit,
        )
        datasets: list[ValidatedDataset] = []
        for window in windows:
            params = build_binance_klines_params(
                symbol=symbol,
                interval=window.interval,
                cursor=window.requested_start,
                requested_end=window.requested_end,
                limit=window.limit,
            )
            payload = _get_json("/api/v3/klines", params)
            dataset = parse_binance_spot_klines(
                payload,
                symbol=symbol,
                interval=window.interval,
                requested_start=window.requested_start,
                requested_end=window.requested_end,
                captured_at=captured_at,
            )
            if len(dataset.bars) != window.limit:
                raise PublicOHLCVError(
                    f"La ventana {window.interval} no contiene todas las velas esperadas."
                )
            step = _INTERVAL_DURATION[window.interval]
            expected_open = window.requested_start
            for bar in dataset.bars:
                if bar.open_time != expected_open:
                    raise PublicOHLCVError(
                        f"La ventana {window.interval} contiene velas ausentes, duplicadas o fuera de orden."
                    )
                expected_open += step
            if expected_open != window.requested_end:
                raise PublicOHLCVError(
                    f"La ventana {window.interval} no cubre por completo el rango solicitado."
                )
            if dataset.manifest.captured_at != captured_at:
                raise PublicOHLCVError("Los intervalos no comparten la misma hora de captura.")
            datasets.append(dataset)
        if len(datasets) != len(windows):
            raise PublicOHLCVError("El lote multitemporal está incompleto.")
        return tuple(datasets)
    except PublicOHLCVError:
        raise
    except Exception as exc:
        raise PublicOHLCVError(
            "No se pudo adquirir y validar el lote multitemporal completo."
        ) from exc
