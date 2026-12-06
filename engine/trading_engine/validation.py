"""Particiones temporales reproducibles para validar backtests sin mezcla de periodos."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from datetime import timedelta
from decimal import Decimal

from .ohlcv import ValidatedDataset, validate_ohlcv_dataset


class SplitError(ValueError):
    """No es posible crear particiones cronológicas válidas."""


@dataclass(frozen=True, slots=True)
class ChronologicalSplit:
    train: ValidatedDataset
    validation: ValidatedDataset
    test: ValidatedDataset
    excluded_open_times: tuple
    train_fraction: Decimal
    validation_fraction: Decimal
    purge_bars: int
    embargo_bars: int


def _interval_delta(interval: str) -> timedelta:
    steps = {
        "1m": timedelta(minutes=1), "3m": timedelta(minutes=3),
        "5m": timedelta(minutes=5), "15m": timedelta(minutes=15),
        "30m": timedelta(minutes=30), "1h": timedelta(hours=1),
        "2h": timedelta(hours=2), "4h": timedelta(hours=4),
        "6h": timedelta(hours=6), "8h": timedelta(hours=8),
        "12h": timedelta(hours=12), "1d": timedelta(days=1),
    }
    try:
        return steps[interval]
    except KeyError:
        raise SplitError("Intervalo no soportado para particiones.") from None


def _subset(dataset: ValidatedDataset, bars: tuple) -> ValidatedDataset:
    first, last = bars[0], bars[-1]
    return validate_ohlcv_dataset(
        bars,
        requested_start=first.open_time,
        requested_end=last.open_time + _interval_delta(first.interval),
        captured_at=dataset.manifest.captured_at,
        allow_gaps=bool(dataset.manifest.gaps),
    )


def split_dataset_chronologically(
    dataset: ValidatedDataset,
    *,
    train_fraction: Decimal,
    validation_fraction: Decimal,
    purge_bars: int = 0,
    embargo_bars: int = 0,
) -> ChronologicalSplit:
    """Divide por orden temporal; test queda al final y no se baraja.

    Las fracciones determinan límites nominales por número de barras. En cada
    frontera, purge_bars elimina observaciones al final del segmento anterior
    y embargo_bars elimina observaciones al principio del segmento siguiente.
    Las barras excluidas se devuelven para que el informe pueda auditarlas.
    """
    if not isinstance(dataset, ValidatedDataset) or not dataset.bars:
        raise SplitError("Se requiere un ValidatedDataset no vacío.")
    for name, value in (
        ("train_fraction", train_fraction),
        ("validation_fraction", validation_fraction),
    ):
        if not isinstance(value, Decimal) or not value.is_finite():
            raise SplitError(f"{name} debe ser Decimal finito.")
        if value <= 0 or value >= 1:
            raise SplitError(f"{name} debe estar entre 0 y 1.")
    if train_fraction + validation_fraction >= 1:
        raise SplitError("Debe quedar una fracción positiva para test.")
    for name, value in (("purge_bars", purge_bars), ("embargo_bars", embargo_bars)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise SplitError(f"{name} debe ser un entero no negativo.")

    bars = dataset.bars
    count = len(bars)
    train_boundary = int(Decimal(count) * train_fraction)
    validation_boundary = int(Decimal(count) * (train_fraction + validation_fraction))

    train_end = train_boundary - purge_bars
    validation_start = train_boundary + embargo_bars
    validation_end = validation_boundary - purge_bars
    test_start = validation_boundary + embargo_bars

    if not (
        train_end > 0
        and validation_start < validation_end
        and test_start < count
        and train_end <= validation_start
        and validation_end <= test_start
    ):
        raise SplitError(
            "La muestra es insuficiente para las fracciones y los márgenes purge/embargo."
        )

    train_bars = bars[:train_end]
    validation_bars = bars[validation_start:validation_end]
    test_bars = bars[test_start:]
    excluded = (
        bars[train_end:validation_start]
        + bars[validation_end:test_start]
    )
    return ChronologicalSplit(
        train=_subset(dataset, train_bars),
        validation=_subset(dataset, validation_bars),
        test=_subset(dataset, test_bars),
        excluded_open_times=tuple(bar.open_time for bar in excluded),
        train_fraction=train_fraction,
        validation_fraction=validation_fraction,
        purge_bars=purge_bars,
        embargo_bars=embargo_bars,
    )



@dataclass(frozen=True, slots=True)
class WalkForwardWindow:
    index: int
    train: ValidatedDataset
    validation: ValidatedDataset
    train_start_index: int
    train_end_index: int
    validation_start_index: int
    validation_end_index: int
    excluded_open_times: tuple[object, ...]
    window_sha256: str


@dataclass(frozen=True, slots=True)
class WalkForwardPlan:
    source_dataset_sha256: str
    windows: tuple[WalkForwardWindow, ...]
    train_bars: int
    validation_bars: int
    step_bars: int
    purge_bars: int
    embargo_bars: int
    plan_sha256: str


def build_walk_forward_plan(
    dataset: ValidatedDataset,
    *,
    train_bars: int,
    validation_bars: int,
    step_bars: int,
    purge_bars: int = 0,
    embargo_bars: int = 0,
    max_windows: int | None = None,
) -> WalkForwardPlan:
    """Construye ventanas expanding/rolling? No: rolling de tamaño fijo.

    El dataset de entrada debe contener exclusivamente el tramo de desarrollo
    (train/validation); el holdout final se debe reservar por separado y no
    pasarse a esta función. Cada validación es posterior a su entrenamiento.
    """
    if not isinstance(dataset, ValidatedDataset) or not dataset.bars:
        raise SplitError("Se requiere un ValidatedDataset no vacío.")
    for name, value in (
        ("train_bars", train_bars),
        ("validation_bars", validation_bars),
        ("step_bars", step_bars),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise SplitError(f"{name} debe ser un entero positivo.")
    for name, value in (("purge_bars", purge_bars), ("embargo_bars", embargo_bars)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise SplitError(f"{name} debe ser un entero no negativo.")
    if max_windows is not None and (
        isinstance(max_windows, bool) or not isinstance(max_windows, int) or max_windows < 1
    ):
        raise SplitError("max_windows debe ser un entero positivo.")
    if purge_bars >= train_bars:
        raise SplitError("purge_bars debe ser menor que train_bars para conservar entrenamiento.")

    minimum = train_bars + purge_bars + embargo_bars + validation_bars
    if len(dataset.bars) < minimum:
        raise SplitError("Dataset insuficiente para una ventana walk-forward.")
    windows = []
    start = 0
    while start + minimum <= len(dataset.bars):
        train_start = start
        train_end = start + train_bars
        validation_start = train_end + purge_bars + embargo_bars
        validation_end = validation_start + validation_bars
        train_slice = dataset.bars[train_start:train_end]
        # Purge bars are removed from the end of train. Embargo bars are
        # removed after the nominal boundary, before validation begins.
        if purge_bars:
            train_slice = train_slice[:-purge_bars]
        validation_slice = dataset.bars[validation_start:validation_end]
        train_data = _subset(dataset, train_slice)
        validation_data = _subset(dataset, validation_slice)
        excluded = (
            dataset.bars[train_end - purge_bars:train_end]
            + dataset.bars[train_end:validation_start]
        )
        identity = {
            "index": len(windows),
            "train_sha256": train_data.manifest.content_sha256,
            "validation_sha256": validation_data.manifest.content_sha256,
            "train_start_index": train_start,
            "train_end_index": train_end - purge_bars,
            "validation_start_index": validation_start,
            "validation_end_index": validation_end,
            "excluded": [bar.open_time.isoformat() for bar in excluded],
        }
        window_hash = hashlib.sha256(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        windows.append(WalkForwardWindow(
            index=len(windows),
            train=train_data,
            validation=validation_data,
            train_start_index=train_start,
            train_end_index=train_end - purge_bars,
            validation_start_index=validation_start,
            validation_end_index=validation_end,
            excluded_open_times=tuple(bar.open_time for bar in excluded),
            window_sha256=window_hash,
        ))
        if max_windows is not None and len(windows) >= max_windows:
            break
        start += step_bars
    if not windows:
        raise SplitError("No se pudo construir ninguna ventana walk-forward.")
    plan_identity = {
        "source_dataset_sha256": dataset.manifest.content_sha256,
        "train_bars": train_bars,
        "validation_bars": validation_bars,
        "step_bars": step_bars,
        "purge_bars": purge_bars,
        "embargo_bars": embargo_bars,
        "windows": [window.window_sha256 for window in windows],
    }
    plan_hash = hashlib.sha256(
        json.dumps(plan_identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return WalkForwardPlan(
        source_dataset_sha256=dataset.manifest.content_sha256,
        windows=tuple(windows),
        train_bars=train_bars,
        validation_bars=validation_bars,
        step_bars=step_bars,
        purge_bars=purge_bars,
        embargo_bars=embargo_bars,
        plan_sha256=plan_hash,
    )
