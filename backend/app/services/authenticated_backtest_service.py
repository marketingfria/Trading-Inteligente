"""Servicio interno para backtests con procedencia autenticada.

No expone una ruta HTTP ni acepta mapas de claves del cliente. La verificación
consulta el registro persistente de claves y consume un recibo anti-replay.
"""
from __future__ import annotations

from typing import Callable
from decimal import Decimal

from sqlalchemy.orm import Session

from trading_engine.backtest import CostModel
from trading_engine.authenticated_walk_forward import (
    AuthenticatedWalkForwardError,
    build_authenticated_walk_forward_plan_from_store,
)
from trading_engine.authenticated_walk_forward import AuthenticatedWalkForwardPlan
from trading_engine.replay_protection import SQLiteReplayProtectionStore
from trading_engine.trusted_keys import SQLiteTrustedKeyStore
from app.services.historical_dataset_recovery import (
    HistoricalDatasetRecoveryError,
    HistoricalDatasetRecoveryService,
)

from trading_engine.walk_forward_runner import (
    TrainableStrategy,
    WalkForwardBacktestRun,
    run_authenticated_walk_forward_backtest_from_store,
)


class AuthenticatedBacktestServiceError(RuntimeError):
    """A persisted source dataset cannot be safely prepared for authenticated backtesting."""


class AuthenticatedBacktestService:
    """Orquesta únicamente backtests offline autenticados."""

    def __init__(
        self,
        *,
        trusted_key_store: SQLiteTrustedKeyStore,
        replay_protection_store: SQLiteReplayProtectionStore,
    ) -> None:
        if not callable(getattr(trusted_key_store, "load_active_public_keys", None)):
            raise ValueError("Se requiere un almacén persistente de claves confiables.")
        if not callable(getattr(replay_protection_store, "claim", None)):
            raise ValueError("Se requiere un almacén persistente anti-replay.")
        self._trusted_key_store = trusted_key_store
        self._replay_protection_store = replay_protection_store

    def run(
        self,
        authenticated_plan: AuthenticatedWalkForwardPlan,
        strategy_factory: Callable[[], TrainableStrategy],
        *,
        starting_cash: Decimal,
        costs: CostModel,
        periods_per_year: int,
        raw_payload: bytes | None = None,
        **evaluation_options: object,
    ) -> WalkForwardBacktestRun:
        """Revalida confianza y anti-replay antes de ajustar cualquier ventana."""
        return run_authenticated_walk_forward_backtest_from_store(
            authenticated_plan,
            strategy_factory,
            trusted_key_store=self._trusted_key_store,
            replay_protection_store=self._replay_protection_store,
            starting_cash=starting_cash,
            costs=costs,
            periods_per_year=periods_per_year,
            raw_payload=raw_payload,
            **evaluation_options,
        )

    def run_persisted(
        self,
        session: Session,
        ingestion_id: str,
        strategy_factory: Callable[[], TrainableStrategy],
        *,
        train_bars: int,
        validation_bars: int,
        step_bars: int,
        starting_cash,
        costs: CostModel,
        periods_per_year: int,
        purge_bars: int = 0,
        embargo_bars: int = 0,
        max_windows: int | None = None,
        **evaluation_options: object,
    ) -> WalkForwardBacktestRun:
        """Recover, authenticate and backtest one persisted ingestion internally.

        The signed evidence is rechecked during recovery, plan construction and
        immediately before the replay claim. No HTTP route or client key map is
        involved. A manifest is consumed before strategy fitting; failed runs
        require a new ingestion rather than replaying the same signed source.
        """
        try:
            trusted_keys = self._trusted_key_store.load_active_public_keys()
            recovered = HistoricalDatasetRecoveryService().load_verified(
                session,
                ingestion_id,
                trusted_public_keys=trusted_keys,
            )
            manifest = recovered.manifest
            if (
                manifest.market != "SPOT"
                or manifest.source != "BINANCE_SPOT_REST"
                or manifest.endpoint != "/api/v3/klines"
            ):
                raise AuthenticatedBacktestServiceError(
                    "El backtest autenticado solo acepta procedencia Binance Spot OHLCV."
                )
            if recovered.download.dataset.manifest.gaps:
                raise AuthenticatedBacktestServiceError(
                    "El backtest causal actual requiere un dataset sin huecos."
                )
            authenticated_plan = build_authenticated_walk_forward_plan_from_store(
                recovered.download.dataset,
                manifest,
                trusted_key_store=self._trusted_key_store,
                train_bars=train_bars,
                validation_bars=validation_bars,
                step_bars=step_bars,
                purge_bars=purge_bars,
                embargo_bars=embargo_bars,
                max_windows=max_windows,
                raw_payload=recovered.download.raw_evidence,
            )
        except AuthenticatedBacktestServiceError:
            raise
        except (HistoricalDatasetRecoveryError, AuthenticatedWalkForwardError, ValueError) as exc:
            raise AuthenticatedBacktestServiceError(
                f"El dataset persistido no pudo autenticarse para backtesting: {exc}"
            ) from exc

        return self.run(
            authenticated_plan,
            strategy_factory,
            starting_cash=starting_cash,
            costs=costs,
            periods_per_year=periods_per_year,
            raw_payload=recovered.download.raw_evidence,
            **evaluation_options,
        )
