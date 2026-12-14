"""Deterministic PERCENT_PRICE reference selection; read-only and fail-closed."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.services.binance_average_price_service import (
    BinanceAveragePriceService,
    BinanceAveragePriceWindowMismatch,
)
from app.services.binance_last_trade_service import BinanceLastTradeService
from app.services.binance_reference_price_service import BinanceReferencePriceService
from app.services.binance_trade_vwap_service import BinanceTradeVwapService


class PercentPriceReferenceSelectionError(Exception):
    """No trustworthy reference price could be selected."""


@dataclass(frozen=True)
class PercentPriceReferenceSnapshot:
    symbol: str
    price: Decimal
    source: str
    interval_minutes: int | None
    source_timestamp: datetime
    received_at: datetime
    metadata: dict


class PercentPriceReferenceSelector:
    """Apply Binance's reference -> exact average -> last-trade precedence."""

    def __init__(
        self,
        *,
        reference_provider=None,
        average_provider=None,
        last_trade_provider=None,
        trade_vwap_provider=None,
    ):
        self._reference = reference_provider or BinanceReferencePriceService()
        self._average = average_provider or BinanceAveragePriceService()
        self._last_trade = last_trade_provider or BinanceLastTradeService()
        self._trade_vwap = trade_vwap_provider or BinanceTradeVwapService()

    def get_reference(self, symbol: str, *, avg_price_mins: int) -> PercentPriceReferenceSnapshot:
        normalized = symbol.strip().upper() if isinstance(symbol, str) else ""
        if (
            not normalized
            or isinstance(avg_price_mins, bool)
            or not isinstance(avg_price_mins, int)
            or avg_price_mins < 0
        ):
            raise PercentPriceReferenceSelectionError("Símbolo o avgPriceMins no válido.")

        try:
            reference = self._reference.get_reference(normalized)
        except Exception as exc:
            raise PercentPriceReferenceSelectionError(
                "No se pudo verificar la referencia primaria de Binance."
            ) from exc
        if reference is not None:
            return PercentPriceReferenceSnapshot(
                symbol=normalized,
                price=reference.price,
                source="BINANCE_REFERENCE_PRICE",
                interval_minutes=None,
                source_timestamp=reference.source_timestamp,
                received_at=reference.received_at,
                metadata={
                    "calculation_type": reference.calculation.calculation_type,
                    "bucket_count": reference.calculation.bucket_count,
                    "bucket_width_ms": reference.calculation.bucket_width_ms,
                    "external_calculation_id": reference.calculation.external_calculation_id,
                },
            )

        if avg_price_mins == 0:
            try:
                trade = self._last_trade.get_last_trade(normalized)
            except Exception as exc:
                raise PercentPriceReferenceSelectionError(
                    "No hay referencia primaria ni última operación verificable."
                ) from exc
            return PercentPriceReferenceSnapshot(
                symbol=normalized,
                price=trade.price,
                source="BINANCE_LAST_TRADE",
                interval_minutes=0,
                source_timestamp=trade.source_timestamp,
                received_at=trade.received_at,
                metadata={"trade_id": trade.trade_id, "age_seconds": str(trade.age_seconds)},
            )

        try:
            average = self._average.get_reference(
                normalized, required_interval_minutes=avg_price_mins
            )
        except BinanceAveragePriceWindowMismatch:
            average = None
        except Exception as exc:
            raise PercentPriceReferenceSelectionError(
                "No se pudo validar el promedio exacto requerido por PERCENT_PRICE."
            ) from exc

        if average is not None:
            return PercentPriceReferenceSnapshot(
                symbol=normalized,
                price=average.price,
                source="BINANCE_AVERAGE_PRICE",
                interval_minutes=average.interval_minutes,
                source_timestamp=average.source_close_time,
                received_at=average.received_at,
                metadata={"age_seconds": str(average.age_seconds)},
            )

        try:
            vwap = self._trade_vwap.get_reference(
                normalized, required_interval_minutes=avg_price_mins
            )
        except Exception as exc:
            raise PercentPriceReferenceSelectionError(
                "No hay promedio con ventana exacta ni VWAP completo verificable."
            ) from exc
        return PercentPriceReferenceSnapshot(
            symbol=normalized,
            price=vwap.price,
            source="BINANCE_AGG_TRADES_VWAP",
            interval_minutes=vwap.interval_minutes,
            source_timestamp=vwap.window_end,
            received_at=vwap.received_at,
            metadata={
                "window_start": vwap.window_start.isoformat(),
                "window_end": vwap.window_end.isoformat(),
                "first_trade_time": vwap.first_trade_time.isoformat(),
                "last_trade_time": vwap.last_trade_time.isoformat(),
                "trade_count": vwap.trade_count,
                "base_quantity": str(vwap.base_quantity),
                "quote_quantity": str(vwap.quote_quantity),
            },
        )


percent_price_reference_selector = PercentPriceReferenceSelector()
