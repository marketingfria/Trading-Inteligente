"""Particiones temporales reproducibles para validar backtests sin mezcla de periodos."""
from __future__ import annotations

from dataclasses import dataclass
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
    units = {"m": 60, "h": 3600, "d": 86400}
    try:
        amount = int(interval[:-1])
        seconds = amount * units[interval[-1]]
    except (ValueError, KeyError, IndexError):
        raise SplitError("Intervalo no soportado para particiones.") from None
    if amount <= 0:
        raise SplitError("Intervalo inválido.")
    return timedelta(seconds=seconds)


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
