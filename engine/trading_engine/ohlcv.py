"""Contratos OHLCV inmutables y validación offline para backtesting.

Este módulo no descarga datos ni se conecta al backend, al ledger o a servicios
de órdenes. Los importes se reciben como Decimal para evitar floats binarios.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import re
from typing import Iterable


_INTERVALS: dict[str, timedelta] = {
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
_SYMBOL_RE = re.compile(r"^[A-Z0-9]{2,30}$")


class OHLCVValidationError(ValueError):
    """El dataset no satisface el contrato histórico."""


def _require_utc(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise OHLCVValidationError(f"{field} debe ser datetime con zona UTC.")
    if value.utcoffset() != timedelta(0):
        raise OHLCVValidationError(f"{field} debe estar expresado en UTC.")


def _decimal(value: Decimal, field: str, *, allow_zero: bool = False) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise OHLCVValidationError(f"{field} debe ser Decimal finito.")
    if value < 0 or (not allow_zero and value == 0):
        qualifier = "no negativo" if allow_zero else "positivo"
        raise OHLCVValidationError(f"{field} debe ser {qualifier}.")


@dataclass(frozen=True, slots=True)
class OHLCVBar:
    symbol: str
    interval: str
    open_time: datetime
    close_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    source: str
    ingested_at: datetime
    is_closed: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.symbol, str) or not _SYMBOL_RE.fullmatch(self.symbol):
            raise OHLCVValidationError("symbol debe ser un símbolo normalizado en mayúsculas.")
        if self.interval not in _INTERVALS:
            raise OHLCVValidationError("Intervalo no soportado.")
        if not isinstance(self.source, str) or not self.source.strip():
            raise OHLCVValidationError("source es obligatorio.")
        _require_utc(self.open_time, "open_time")
        _require_utc(self.close_time, "close_time")
        _require_utc(self.ingested_at, "ingested_at")
        if self.close_time <= self.open_time:
            raise OHLCVValidationError("close_time debe ser posterior a open_time.")
        if self.close_time >= self.open_time + _INTERVALS[self.interval]:
            raise OHLCVValidationError(
                "close_time debe ser anterior a la apertura de la siguiente barra."
            )
        if not isinstance(self.is_closed, bool):
            raise OHLCVValidationError("is_closed debe ser booleano.")
        if not self.is_closed:
            raise OHLCVValidationError("No se admiten barras todavía abiertas.")
        for field in ("open", "high", "low", "close"):
            _decimal(getattr(self, field), field)
        _decimal(self.volume, "volume", allow_zero=True)
        if self.low > min(self.open, self.close):
            raise OHLCVValidationError("low no puede superar open ni close.")
        if self.high < max(self.open, self.close):
            raise OHLCVValidationError("high no puede ser inferior a open ni close.")
        if self.low > self.high:
            raise OHLCVValidationError("low no puede superar high.")


@dataclass(frozen=True, slots=True)
class DatasetManifest:
    source: str
    symbol: str
    interval: str
    requested_start: datetime
    requested_end: datetime
    captured_at: datetime
    bar_count: int
    gaps: tuple[datetime, ...]
    content_sha256: str


@dataclass(frozen=True, slots=True)
class ValidatedDataset:
    bars: tuple[OHLCVBar, ...]
    manifest: DatasetManifest


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _canonical_bar(bar: OHLCVBar) -> dict[str, str]:
    return {
        "symbol": bar.symbol,
        "interval": bar.interval,
        "open_time": _iso(bar.open_time),
        "close_time": _iso(bar.close_time),
        "open": str(bar.open),
        "high": str(bar.high),
        "low": str(bar.low),
        "close": str(bar.close),
        "volume": str(bar.volume),
        "source": bar.source,
        "ingested_at": _iso(bar.ingested_at),
    }


def ohlcv_bar_sha256(bar: OHLCVBar) -> str:
    """Fingerprint determinista de una barra OHLCV canónica."""
    if not isinstance(bar, OHLCVBar):
        raise OHLCVValidationError("bar debe ser OHLCVBar.")
    canonical = json.dumps(
        _canonical_bar(bar),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def validate_ohlcv_dataset(
    bars: Iterable[OHLCVBar],
    *,
    requested_start: datetime,
    requested_end: datetime,
    captured_at: datetime,
    allow_gaps: bool = False,
) -> ValidatedDataset:
    """Valida una secuencia cronológica y genera un manifiesto con SHA-256."""
    _require_utc(requested_start, "requested_start")
    _require_utc(requested_end, "requested_end")
    _require_utc(captured_at, "captured_at")
    if requested_end <= requested_start:
        raise OHLCVValidationError("requested_end debe ser posterior a requested_start.")

    items = tuple(bars)
    if not items:
        raise OHLCVValidationError("El dataset no puede estar vacío.")
    if any(not isinstance(bar, OHLCVBar) for bar in items):
        raise OHLCVValidationError("Todos los elementos deben ser OHLCVBar.")

    first = items[0]
    seen: set[datetime] = set()
    previous: OHLCVBar | None = None
    gaps: list[datetime] = []
    expected_step = _INTERVALS[first.interval]
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    if (first.open_time - epoch) % expected_step != timedelta(0):
        raise OHLCVValidationError(
            "El primer timestamp no está alineado con el límite UTC del intervalo."
        )

    for bar in items:
        if bar.symbol != first.symbol or bar.interval != first.interval:
            raise OHLCVValidationError("No se pueden mezclar símbolos o intervalos.")
        if bar.source != first.source:
            raise OHLCVValidationError("No se pueden mezclar fuentes en un mismo dataset.")
        if bar.close_time >= captured_at:
            raise OHLCVValidationError(
                "No se admiten barras cuyo cierre sea igual o posterior a captured_at."
            )
        if bar.ingested_at > captured_at:
            raise OHLCVValidationError(
                "ingested_at no puede ser posterior a captured_at."
            )
        if bar.open_time in seen:
            raise OHLCVValidationError("Hay timestamps duplicados.")
        seen.add(bar.open_time)
        if previous is not None:
            if bar.open_time <= previous.open_time:
                raise OHLCVValidationError("Las barras deben estar en orden temporal estricto.")
            expected = previous.open_time + expected_step
            while expected < bar.open_time:
                gaps.append(expected)
                expected += expected_step
            if expected != bar.open_time:
                raise OHLCVValidationError("El timestamp no está alineado con el intervalo.")
        previous = bar

    if items[0].open_time < requested_start or items[-1].open_time >= requested_end:
        raise OHLCVValidationError("Las barras quedan fuera del rango solicitado.")
    if gaps and not allow_gaps:
        raise OHLCVValidationError(f"Dataset con {len(gaps)} hueco(s); rechazo por defecto.")

    canonical = json.dumps(
        [_canonical_bar(bar) for bar in items],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    digest = hashlib.sha256(canonical).hexdigest()
    manifest = DatasetManifest(
        source=first.source,
        symbol=first.symbol,
        interval=first.interval,
        requested_start=requested_start,
        requested_end=requested_end,
        captured_at=captured_at,
        bar_count=len(items),
        gaps=tuple(gaps),
        content_sha256=digest,
    )
    return ValidatedDataset(bars=items, manifest=manifest)
