"""Particiones temporales reproducibles para validar backtests sin mezcla de periodos."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from datetime import datetime, timedelta
from decimal import Decimal

from .ohlcv import ValidatedDataset, ohlcv_bar_sha256, validate_ohlcv_dataset


class SplitError(ValueError):
    """No es posible crear particiones cronológicas válidas."""


_SPLIT_CONSTRUCTION_TOKEN = object()


@dataclass(frozen=True, slots=True, init=False)
class DevelopmentSet:
    """Tramo de desarrollo emitido por el split; nunca contiene el holdout."""

    dataset: ValidatedDataset
    source_dataset_sha256: str
    holdout_dataset_sha256: str
    holdout_start: datetime
    train_fraction: Decimal
    validation_fraction: Decimal
    purge_bars: int
    embargo_bars: int
    split_sha256: str

    def __init__(
        self, dataset: ValidatedDataset, source_dataset_sha256: str,
        holdout_dataset_sha256: str, holdout_start: datetime,
        train_fraction: Decimal, validation_fraction: Decimal,
        purge_bars: int, embargo_bars: int, split_sha256: str, *, _token=None,
    ):
        if _token is not _SPLIT_CONSTRUCTION_TOKEN:
            raise SplitError("DevelopmentSet solo puede proceder de un split cronológico validado.")
        object.__setattr__(self, "dataset", dataset)
        object.__setattr__(self, "source_dataset_sha256", source_dataset_sha256)
        object.__setattr__(self, "holdout_dataset_sha256", holdout_dataset_sha256)
        object.__setattr__(self, "holdout_start", holdout_start)
        object.__setattr__(self, "train_fraction", train_fraction)
        object.__setattr__(self, "validation_fraction", validation_fraction)
        object.__setattr__(self, "purge_bars", purge_bars)
        object.__setattr__(self, "embargo_bars", embargo_bars)
        object.__setattr__(self, "split_sha256", split_sha256)


@dataclass(frozen=True, slots=True, init=False)
class HoldoutSet:
    """Periodo final reservado; separado del tramo de desarrollo."""

    dataset: ValidatedDataset
    source_dataset_sha256: str
    development_dataset_sha256: str
    holdout_start: datetime
    split_sha256: str

    def __init__(
        self, dataset: ValidatedDataset, source_dataset_sha256: str,
        development_dataset_sha256: str, holdout_start: datetime, split_sha256: str, *, _token=None,
    ):
        if _token is not _SPLIT_CONSTRUCTION_TOKEN:
            raise SplitError("HoldoutSet solo puede proceder de un split cronológico validado.")
        object.__setattr__(self, "dataset", dataset)
        object.__setattr__(self, "source_dataset_sha256", source_dataset_sha256)
        object.__setattr__(self, "development_dataset_sha256", development_dataset_sha256)
        object.__setattr__(self, "holdout_start", holdout_start)
        object.__setattr__(self, "split_sha256", split_sha256)


@dataclass(frozen=True, slots=True)
class ChronologicalSplit:
    train: ValidatedDataset
    validation: ValidatedDataset
    test: ValidatedDataset
    development: DevelopmentSet
    holdout: HoldoutSet
    source_dataset: ValidatedDataset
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
    train_data = _subset(dataset, train_bars)
    validation_data = _subset(dataset, validation_bars)
    test_data = _subset(dataset, test_bars)
    development_bars = bars[:validation_end]
    development_data = _subset(dataset, development_bars)
    split_identity = {
        "source_dataset_sha256": dataset.manifest.content_sha256,
        "development_dataset_sha256": development_data.manifest.content_sha256,
        "holdout_dataset_sha256": test_data.manifest.content_sha256,
        "development_bar_count": len(development_data.bars),
        "holdout_bar_count": len(test_data.bars),
        "holdout_start": test_data.bars[0].open_time.isoformat(),
        "excluded": [bar.open_time.isoformat() for bar in excluded],
        "train_fraction": str(train_fraction),
        "validation_fraction": str(validation_fraction),
        "purge_bars": purge_bars,
        "embargo_bars": embargo_bars,
    }
    split_hash = hashlib.sha256(
        json.dumps(split_identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    development = DevelopmentSet(
        development_data, dataset.manifest.content_sha256,
        test_data.manifest.content_sha256, test_data.bars[0].open_time,
        train_fraction, validation_fraction, purge_bars, embargo_bars, split_hash,
        _token=_SPLIT_CONSTRUCTION_TOKEN,
    )
    holdout = HoldoutSet(
        test_data, dataset.manifest.content_sha256,
        development_data.manifest.content_sha256, test_data.bars[0].open_time, split_hash,
        _token=_SPLIT_CONSTRUCTION_TOKEN,
    )
    return ChronologicalSplit(
        train=train_data,
        validation=validation_data,
        test=test_data,
        development=development,
        holdout=holdout,
        source_dataset=dataset,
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
    development_split_sha256: str
    reserved_holdout_sha256: str
    reserved_holdout_start: datetime
    source_bar_count: int
    source_bar_open_times: tuple[datetime, ...]
    source_bar_sha256: tuple[str, ...]
    windows: tuple[WalkForwardWindow, ...]
    train_bars: int
    validation_bars: int
    step_bars: int
    purge_bars: int
    embargo_bars: int
    plan_sha256: str


def build_walk_forward_plan(
    dataset: DevelopmentSet,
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
    if not isinstance(dataset, DevelopmentSet):
        raise SplitError("Walk-forward requiere DevelopmentSet; no acepta datasets arbitrarios ni HoldoutSet.")
    development = dataset
    dataset = development.dataset
    if not dataset.bars:
        raise SplitError("DevelopmentSet no puede estar vacío.")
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
        "development_split_sha256": development.split_sha256,
        "reserved_holdout_sha256": development.holdout_dataset_sha256,
        "reserved_holdout_start": development.holdout_start.isoformat(),
        "source_bar_count": len(dataset.bars),
        "source_bar_open_times": [bar.open_time.isoformat() for bar in dataset.bars],
        "source_bar_sha256": [ohlcv_bar_sha256(bar) for bar in dataset.bars],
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
        development_split_sha256=development.split_sha256,
        reserved_holdout_sha256=development.holdout_dataset_sha256,
        reserved_holdout_start=development.holdout_start,
        source_bar_count=len(dataset.bars),
        source_bar_open_times=tuple(bar.open_time for bar in dataset.bars),
        source_bar_sha256=tuple(ohlcv_bar_sha256(bar) for bar in dataset.bars),
        windows=tuple(windows),
        train_bars=train_bars,
        validation_bars=validation_bars,
        step_bars=step_bars,
        purge_bars=purge_bars,
        embargo_bars=embargo_bars,
        plan_sha256=plan_hash,
    )



def validate_walk_forward_plan(plan: WalkForwardPlan) -> None:
    """Verifica estructura, datasets y hashes antes de confiar en un plan externo.

    No conserva las barras originales: el hash identifica el contenido de origen
    y source_bar_count limita los índices, pero ninguno demuestra por sí solo
    que las particiones pertenezcan criptográficamente a ese origen. Para eso
    haría falta una referencia externa autenticada o pruebas de inclusión.
    """
    if not isinstance(plan, WalkForwardPlan) or not isinstance(plan.windows, tuple) or not plan.windows:
        raise SplitError("Se requiere un WalkForwardPlan no vacío.")
    for name in ("train_bars", "validation_bars", "step_bars"):
        value = getattr(plan, name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise SplitError(f"{name} debe ser un entero positivo.")
    for name in ("purge_bars", "embargo_bars"):
        value = getattr(plan, name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise SplitError(f"{name} debe ser un entero no negativo.")
    if plan.purge_bars >= plan.train_bars:
        raise SplitError("purge_bars debe ser menor que train_bars.")
    if not _is_sha256(plan.source_dataset_sha256):
        raise SplitError("El hash del dataset de desarrollo no es SHA-256 válido.")
    if not _is_sha256(plan.development_split_sha256) or not _is_sha256(plan.reserved_holdout_sha256):
        raise SplitError("La identidad del split y del holdout debe ser SHA-256 válido.")
    if (
        not isinstance(plan.reserved_holdout_start, datetime)
        or plan.reserved_holdout_start.tzinfo is None
        or plan.reserved_holdout_start.utcoffset() != timedelta(0)
    ):
        raise SplitError("El inicio del holdout reservado debe ser datetime UTC.")
    if (
        isinstance(plan.source_bar_count, bool)
        or not isinstance(plan.source_bar_count, int)
        or plan.source_bar_count < 1
    ):
        raise SplitError("source_bar_count debe ser un entero positivo.")
    if (
        not isinstance(plan.source_bar_open_times, tuple)
        or not isinstance(plan.source_bar_sha256, tuple)
        or len(plan.source_bar_open_times) != plan.source_bar_count
        or len(plan.source_bar_sha256) != plan.source_bar_count
    ):
        raise SplitError("El índice de origen debe contener una entrada por cada barra.")
    if any(
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() != timedelta(0)
        for value in plan.source_bar_open_times
    ):
        raise SplitError("Los timestamps del índice de origen deben ser datetime UTC.")
    if any(
        plan.source_bar_open_times[i] >= plan.source_bar_open_times[i + 1]
        for i in range(len(plan.source_bar_open_times) - 1)
    ):
        raise SplitError("Los timestamps del índice de origen deben estar en orden estricto.")
    if any(not _is_sha256(value) for value in plan.source_bar_sha256):
        raise SplitError("Cada fingerprint del índice de origen debe ser SHA-256 válido.")
    if plan.source_bar_open_times[-1] >= plan.reserved_holdout_start:
        raise SplitError("El dataset del plan incluye barras del holdout reservado.")

    common_metadata = None
    window_hashes = []
    for position, window in enumerate(plan.windows):
        if not isinstance(window, WalkForwardWindow) or window.index != position:
            raise SplitError("Los índices de las ventanas deben ser consecutivos y ordenados.")
        if not isinstance(window.excluded_open_times, tuple):
            raise SplitError("excluded_open_times debe ser una tupla.")
        for name in (
            "train_start_index", "train_end_index",
            "validation_start_index", "validation_end_index",
        ):
            value = getattr(window, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise SplitError(f"{name} debe ser un índice entero no negativo.")
        if not (
            window.train_end_index > window.train_start_index
            and window.validation_end_index > window.validation_start_index
        ):
            raise SplitError("Los rangos de índices de train y validation deben ser no vacíos.")
        if window.validation_end_index > plan.source_bar_count:
            raise SplitError("Los índices de la ventana exceden el tamaño del dataset de origen.")
        expected_train_end = window.train_start_index + plan.train_bars - plan.purge_bars
        expected_validation_start = (
            window.train_start_index + plan.train_bars
            + plan.purge_bars + plan.embargo_bars
        )
        expected_validation_end = expected_validation_start + plan.validation_bars
        if (
            window.train_end_index != expected_train_end
            or window.validation_start_index != expected_validation_start
            or window.validation_end_index != expected_validation_end
        ):
            raise SplitError("Los índices de la ventana no corresponden a la configuración del plan.")
        if position and (
            window.train_start_index
            != plan.windows[position - 1].train_start_index + plan.step_bars
        ):
            raise SplitError("Las ventanas no avanzan según step_bars.")
        if len(window.excluded_open_times) != 2 * plan.purge_bars + plan.embargo_bars:
            raise SplitError("El registro de barras excluidas no coincide con purge/embargo.")
        if any(
            not isinstance(value, datetime)
            or value.tzinfo is None
            or value.utcoffset() != timedelta(0)
            for value in window.excluded_open_times
        ):
            raise SplitError("Las fechas excluidas deben ser datetime UTC.")
        if any(
            window.excluded_open_times[i] >= window.excluded_open_times[i + 1]
            for i in range(len(window.excluded_open_times) - 1)
        ):
            raise SplitError("Las fechas excluidas deben estar en orden estricto.")

        for label, dataset, expected_count, start_index, end_index in (
            ("train", window.train, plan.train_bars - plan.purge_bars,
             window.train_start_index, window.train_end_index),
            ("validation", window.validation, plan.validation_bars,
             window.validation_start_index, window.validation_end_index),
        ):
            if not isinstance(dataset, ValidatedDataset):
                raise SplitError(f"El dataset {label} no es ValidatedDataset.")
            manifest = dataset.manifest
            if len(dataset.bars) != expected_count or manifest.bar_count != expected_count:
                raise SplitError(f"El tamaño del dataset {label} no coincide con el plan.")
            try:
                rebuilt = validate_ohlcv_dataset(
                    dataset.bars,
                    requested_start=manifest.requested_start,
                    requested_end=manifest.requested_end,
                    captured_at=manifest.captured_at,
                    allow_gaps=bool(manifest.gaps),
                )
            except (TypeError, ValueError, AttributeError) as exc:
                raise SplitError(f"El dataset {label} no supera la revalidación: {exc}") from exc
            if rebuilt.manifest != manifest:
                raise SplitError(f"El manifiesto o hash del dataset {label} no coincide con sus barras.")

        train = window.train
        validation = window.validation
        metadata = (
            train.manifest.symbol, train.manifest.interval, train.manifest.source
        )
        validation_metadata = (
            validation.manifest.symbol,
            validation.manifest.interval,
            validation.manifest.source,
        )
        if metadata != validation_metadata:
            raise SplitError("Train y validation deben compartir símbolo, intervalo y fuente.")
        if common_metadata is None:
            common_metadata = metadata
        elif metadata != common_metadata:
            raise SplitError("Todas las ventanas deben compartir símbolo, intervalo y fuente.")
        if train.bars[-1].close_time >= validation.bars[0].open_time:
            raise SplitError("Train y validation se solapan o no están separados cronológicamente.")
        excluded = window.excluded_open_times
        interval_step = _interval_delta(train.manifest.interval)
        epoch = datetime(1970, 1, 1, tzinfo=train.bars[0].open_time.tzinfo)
        for excluded_open in excluded:
            if (excluded_open - epoch) % interval_step != timedelta(0):
                raise SplitError(
                    "Las fechas excluidas no están alineadas con la cadencia UTC del intervalo."
                )
            if not (
                train.bars[-1].open_time < excluded_open
                < validation.bars[0].open_time
            ):
                raise SplitError(
                    "Las fechas excluidas deben quedar estrictamente entre train y validation."
                )
        if train.bars[-1].close_time >= validation.bars[0].open_time:
            raise SplitError("Train y validation se solapan o no están separados cronológicamente.")
        if window.excluded_open_times != plan.source_bar_open_times[
            window.train_end_index:window.validation_start_index
        ]:
            raise SplitError("Las barras excluidas no coinciden con sus índices en el dataset de origen.")
        for label, dataset, start_index, end_index in (
            ("train", train, window.train_start_index, window.train_end_index),
            ("validation", validation, window.validation_start_index, window.validation_end_index),
        ):
            expected_source_hashes = plan.source_bar_sha256[start_index:end_index]
            actual_source_hashes = tuple(ohlcv_bar_sha256(bar) for bar in dataset.bars)
            expected_source_times = plan.source_bar_open_times[start_index:end_index]
            actual_source_times = tuple(bar.open_time for bar in dataset.bars)
            if actual_source_hashes != expected_source_hashes or actual_source_times != expected_source_times:
                raise SplitError(
                    f"El dataset {label} no coincide con las barras de sus índices de origen."
                )

        identity = {
            "index": window.index,
            "train_sha256": train.manifest.content_sha256,
            "validation_sha256": validation.manifest.content_sha256,
            "train_start_index": window.train_start_index,
            "train_end_index": window.train_end_index,
            "validation_start_index": window.validation_start_index,
            "validation_end_index": window.validation_end_index,
            "excluded": [value.isoformat() for value in excluded],
        }
        expected_window_hash = hashlib.sha256(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        if window.window_sha256 != expected_window_hash:
            raise SplitError(f"El hash de la ventana {position} no coincide con su contenido.")
        window_hashes.append(window.window_sha256)

    plan_identity = {
        "source_dataset_sha256": plan.source_dataset_sha256,
        "development_split_sha256": plan.development_split_sha256,
        "reserved_holdout_sha256": plan.reserved_holdout_sha256,
        "reserved_holdout_start": plan.reserved_holdout_start.isoformat(),
        "source_bar_count": plan.source_bar_count,
        "source_bar_open_times": [value.isoformat() for value in plan.source_bar_open_times],
        "source_bar_sha256": list(plan.source_bar_sha256),
        "train_bars": plan.train_bars,
        "validation_bars": plan.validation_bars,
        "step_bars": plan.step_bars,
        "purge_bars": plan.purge_bars,
        "embargo_bars": plan.embargo_bars,
        "windows": window_hashes,
    }
    expected_plan_hash = hashlib.sha256(
        json.dumps(plan_identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if plan.plan_sha256 != expected_plan_hash:
        raise SplitError("El hash del plan no coincide con su configuración y ventanas.")


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )
