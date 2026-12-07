"""Bounded, read-only Binance Spot historical OHLCV downloader.

The HTTP destination is fixed in code. The transport is injectable for tests;
no API key, user-supplied URL, trading endpoint, or order capability exists.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import math
import re
import time
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from trading_engine.binance_klines_pagination import (
    MAX_KLINES_LIMIT,
    BinanceKlinePaginationError,
    build_binance_klines_params,
    next_binance_klines_cursor,
)
from trading_engine.ohlcv import OHLCVBar, ValidatedDataset, validate_ohlcv_dataset


_ENDPOINT = "https://data-api.binance.vision/api/v3/klines"
_SOURCE = "BINANCE_SPOT_REST"
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_MAX_RAW_EVIDENCE_BYTES = 32 * 1024 * 1024
_DECIMAL_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?$")
_INTERVAL_DURATION = {
    "1m": timedelta(minutes=1),
    "3m": timedelta(minutes=3),
    "5m": timedelta(minutes=5),
    "15m": timedelta(minutes=15),
    "30m": timedelta(minutes=30),
    "1h": timedelta(hours=1),
    "2h": timedelta(hours=2),
    "4h": timedelta(hours=4),
    "6h": timedelta(hours=6),
    "8h": timedelta(hours=8),
    "12h": timedelta(hours=12),
    "1d": timedelta(days=1),
}


class BinanceHistoricalDataError(RuntimeError):
    """Binance historical data could not be fetched or validated."""


@dataclass(frozen=True, slots=True)
class HistoricalKlineDownload:
    dataset: ValidatedDataset
    raw_payload_sha256: str
    raw_evidence: bytes
    page_count: int


def _utc_ms(value: datetime) -> int:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise BinanceHistoricalDataError("Los timestamps deben incluir zona UTC.")
    delta = value - _EPOCH
    if delta.microseconds % 1000:
        raise BinanceHistoricalDataError("Los timestamps deben tener precisión de milisegundos.")
    return delta.days * 86_400_000 + delta.seconds * 1000 + delta.microseconds // 1000


def _datetime_ms(value: object, field: str) -> datetime:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise BinanceHistoricalDataError(f"{field} de Binance no es válido.")
    try:
        return _EPOCH + timedelta(milliseconds=value)
    except OverflowError as exc:
        raise BinanceHistoricalDataError(f"{field} fuera de rango.") from exc


def _decimal(value: object, field: str, *, allow_zero: bool = False) -> Decimal:
    if not isinstance(value, str) or not _DECIMAL_RE.fullmatch(value):
        raise BinanceHistoricalDataError(f"{field} debe llegar como decimal Binance sin formato ambiguo.")
    try:
        result = Decimal(value)
    except (InvalidOperation, ValueError) as exc:
        raise BinanceHistoricalDataError(f"{field} no es un decimal válido.") from exc
    if not result.is_finite() or result < 0 or (not allow_zero and result == 0):
        raise BinanceHistoricalDataError(f"{field} debe ser finito y válido.")
    return result


class BinanceHistoricalKlineClient:
    """Downloads and validates a bounded time range of closed Spot candles."""

    def __init__(
        self,
        *,
        transport: Callable[[dict[str, str | int], float], bytes] | None = None,
        timeout: float = 8.0,
        max_retries: int = 3,
        max_pages: int = 150,
        max_range: timedelta = timedelta(days=90),
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or timeout <= 0
            or isinstance(max_retries, bool)
            or not isinstance(max_retries, int)
            or max_retries < 0
            or isinstance(max_pages, bool)
            or not isinstance(max_pages, int)
            or max_pages < 1
            or not isinstance(max_range, timedelta)
            or max_range <= timedelta(0)
            or not callable(sleep)
            or (transport is not None and not callable(transport))
        ):
            raise ValueError("La configuración del descargador no es válida.")
        self._transport = transport or self._http_get
        self._timeout = timeout
        self._max_retries = max_retries
        self._max_pages = max_pages
        self._max_range = max_range
        self._sleep = sleep

    @staticmethod
    def _http_get(params: dict[str, str | int], timeout: float) -> bytes:
        request = Request(
            _ENDPOINT + "?" + urlencode(params),
            headers={"Accept": "application/json", "User-Agent": "Trading-Inteligente/0.1"},
            method="GET",
        )
        with urlopen(request, timeout=timeout) as response:
            body = response.read(_MAX_RESPONSE_BYTES + 1)
        if len(body) > _MAX_RESPONSE_BYTES:
            raise BinanceHistoricalDataError("Respuesta de Binance supera el tamaño permitido.")
        return body

    def _fetch_page(self, params: dict[str, str | int]) -> bytes:
        for attempt in range(self._max_retries + 1):
            try:
                body = self._transport(params, self._timeout)
                if not isinstance(body, bytes) or len(body) > _MAX_RESPONSE_BYTES:
                    raise BinanceHistoricalDataError("Respuesta HTTP inválida o demasiado grande.")
                return body
            except HTTPError as exc:
                if exc.code not in {418, 429, 500, 502, 503, 504} or attempt >= self._max_retries:
                    raise BinanceHistoricalDataError(f"Binance devolvió HTTP {exc.code}.") from exc
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                try:
                    delay = min(max(float(retry_after), 0.0), 5.0) if retry_after else min(0.5 * (2 ** attempt), 2.0)
                except ValueError:
                    delay = min(0.5 * (2 ** attempt), 2.0)
                self._sleep(delay)
            except (URLError, TimeoutError, OSError) as exc:
                if attempt >= self._max_retries:
                    raise BinanceHistoricalDataError("No se pudo conectar con Binance.") from exc
                self._sleep(min(0.5 * (2 ** attempt), 2.0))
        raise BinanceHistoricalDataError("Se agotaron los reintentos de Binance.")

    def download(
        self,
        *,
        symbol: str,
        interval: str,
        requested_start: datetime,
        requested_end: datetime,
        captured_at: datetime | None = None,
        allow_gaps: bool = False,
        limit: int = MAX_KLINES_LIMIT,
    ) -> HistoricalKlineDownload:
        start_ms = _utc_ms(requested_start)
        end_ms = _utc_ms(requested_end)
        captured = captured_at or datetime.now(timezone.utc)
        captured_ms = _utc_ms(captured)
        if end_ms <= start_ms or requested_end - requested_start > self._max_range:
            raise BinanceHistoricalDataError("El rango solicitado está vacío o supera el máximo permitido.")
        if end_ms > captured_ms:
            raise BinanceHistoricalDataError("El final solicitado no puede estar en el futuro.")
        if not isinstance(allow_gaps, bool):
            raise BinanceHistoricalDataError("allow_gaps debe ser booleano.")
        bars: list[OHLCVBar] = []
        raw_digest = sha256()
        raw_evidence_parts: list[bytes] = []
        raw_evidence_size = 0
        cursor = requested_start
        pages = 0
        while cursor < requested_end:
            if pages >= self._max_pages:
                raise BinanceHistoricalDataError("Se alcanzó el máximo de páginas permitido.")
            try:
                params = build_binance_klines_params(
                    symbol=symbol,
                    interval=interval,
                    cursor=cursor,
                    requested_end=requested_end,
                    limit=limit,
                )
            except BinanceKlinePaginationError as exc:
                raise BinanceHistoricalDataError(str(exc)) from exc
            raw = self._fetch_page(params)
            # Length-prefix each exact page body so different page boundaries
            # cannot produce the same concatenated byte stream.
            page_prefix = len(raw).to_bytes(8, byteorder="big", signed=False)
            raw_evidence_size += len(page_prefix) + len(raw)
            if raw_evidence_size > _MAX_RAW_EVIDENCE_BYTES:
                raise BinanceHistoricalDataError("La evidencia bruta supera el máximo acumulado de 32 MiB.")
            raw_digest.update(page_prefix)
            raw_digest.update(raw)
            raw_evidence_parts.extend((page_prefix, raw))
            pages += 1
            try:
                payload = json.loads(raw)
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise BinanceHistoricalDataError("Binance devolvió JSON inválido.") from exc
            if not isinstance(payload, list):
                raise BinanceHistoricalDataError("La respuesta de klines debe ser una lista.")
            if len(payload) > limit:
                raise BinanceHistoricalDataError("Binance devolvió más velas que el límite solicitado.")
            if not payload:
                break

            previous_open_ms: int | None = None
            last_open: datetime | None = None
            for row in payload:
                if not isinstance(row, list) or len(row) != 12:
                    raise BinanceHistoricalDataError("Una vela Binance no tiene los 12 campos esperados.")
                open_at = _datetime_ms(row[0], "open_time")
                close_at = _datetime_ms(row[6], "close_time")
                open_ms = row[0]
                if previous_open_ms is not None and open_ms <= previous_open_ms:
                    raise BinanceHistoricalDataError("Las velas de una página no están en orden estricto.")
                previous_open_ms = open_ms
                last_open = open_at
                if open_at < requested_start or open_at >= requested_end:
                    raise BinanceHistoricalDataError("Binance devolvió una vela fuera del rango solicitado.")
                expected_close = open_at + _INTERVAL_DURATION[interval] - timedelta(milliseconds=1)
                if close_at != expected_close:
                    raise BinanceHistoricalDataError("close_time no coincide con el intervalo Binance.")
                # Validate every documented Binance kline field, not only OHLCV.
                _decimal(row[7], "quote_asset_volume", allow_zero=True)
                if isinstance(row[8], bool) or not isinstance(row[8], int) or row[8] < 0:
                    raise BinanceHistoricalDataError("number_of_trades debe ser entero no negativo.")
                _decimal(row[9], "taker_buy_base_volume", allow_zero=True)
                _decimal(row[10], "taker_buy_quote_volume", allow_zero=True)
                if not isinstance(row[11], str):
                    raise BinanceHistoricalDataError("El campo ignore de Binance debe ser texto.")
                if close_at >= captured:
                    continue
                bars.append(OHLCVBar(
                    symbol=symbol,
                    interval=interval,
                    open_time=open_at,
                    close_time=close_at,
                    open=_decimal(row[1], "open"),
                    high=_decimal(row[2], "high"),
                    low=_decimal(row[3], "low"),
                    close=_decimal(row[4], "close"),
                    volume=_decimal(row[5], "volume", allow_zero=True),
                    source=_SOURCE,
                    ingested_at=captured,
                ))
            if last_open is None or len(payload) < limit:
                break
            try:
                next_cursor = next_binance_klines_cursor(
                    last_open_time=last_open,
                    interval=interval,
                    requested_end=requested_end,
                )
            except BinanceKlinePaginationError as exc:
                raise BinanceHistoricalDataError(str(exc)) from exc
            if next_cursor is None:
                break
            if next_cursor <= cursor:
                raise BinanceHistoricalDataError("El cursor de Binance no avanzó; se detuvo la descarga.")
            cursor = next_cursor

        if bars:
            expected_last_open = requested_end - _INTERVAL_DURATION[interval]
            if bars[0].open_time != requested_start:
                raise BinanceHistoricalDataError("Falta la primera vela del rango solicitado.")
            if bars[-1].open_time != expected_last_open:
                raise BinanceHistoricalDataError("Falta la última vela del rango solicitado.")
        try:
            dataset = validate_ohlcv_dataset(
                bars,
                requested_start=requested_start,
                requested_end=requested_end,
                captured_at=captured,
                allow_gaps=allow_gaps,
            )
        except ValueError as exc:
            raise BinanceHistoricalDataError(f"Dataset OHLCV rechazado: {exc}") from exc
        return HistoricalKlineDownload(
            dataset=dataset,
            raw_payload_sha256=raw_digest.hexdigest(),
            raw_evidence=b"".join(raw_evidence_parts),
            page_count=pages,
        )
