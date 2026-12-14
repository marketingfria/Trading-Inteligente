"""Estrategias deterministas de referencia para investigación offline.

No son recomendaciones ni estrategias aprobadas para operar.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .backtest import MarketSignal, SignalAction
from .ohlcv import ValidatedDataset
from .walk_forward_runner import FittedStrategy


class StrategyConfigurationError(ValueError):
    """Datos o configuración insuficientes para ajustar una estrategia."""


@dataclass(frozen=True, slots=True)
class TrainingMeanThreshold:
    """Baseline: entra sobre la media de cierres de train y sale al perderla.

    El umbral se calcula una sola vez con train. No usa indicadores futuros,
    optimización de parámetros ni datos de validación durante el ajuste.
    """

    threshold: Decimal

    def generate_signal(
        self, bar, *, has_open_position: bool
    ) -> MarketSignal | None:
        if has_open_position:
            if bar.close <= self.threshold:
                return MarketSignal(SignalAction.EXIT_LONG, bar.close_time)
            return None
        if bar.close > self.threshold:
            return MarketSignal(
                SignalAction.ENTER_LONG, bar.close_time, Decimal("1")
            )
        return None


@dataclass(frozen=True, slots=True)
class TrainingMeanThresholdFactory:
    """Factory trainable sin parámetros optimizables."""

    def fit(self, training_data: ValidatedDataset) -> FittedStrategy:
        if not isinstance(training_data, ValidatedDataset) or not training_data.bars:
            raise StrategyConfigurationError("Se requiere un train validado no vacío.")
        closes = tuple(bar.close for bar in training_data.bars)
        threshold = sum(closes, Decimal("0")) / Decimal(len(closes))
        if not threshold.is_finite() or threshold <= 0:
            raise StrategyConfigurationError("El umbral calculado no es válido.")
        return TrainingMeanThreshold(threshold)
