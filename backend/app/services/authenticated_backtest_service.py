"""Servicio interno para backtests con procedencia autenticada.

No expone una ruta HTTP ni acepta mapas de claves del cliente. La verificación
consulta el registro persistente de claves y consume un recibo anti-replay.
"""
from __future__ import annotations

from typing import Callable

from trading_engine.backtest import CostModel
from trading_engine.authenticated_walk_forward import AuthenticatedWalkForwardPlan
from trading_engine.replay_protection import SQLiteReplayProtectionStore
from trading_engine.trusted_keys import SQLiteTrustedKeyStore
from trading_engine.walk_forward_runner import (
    TrainableStrategy,
    WalkForwardBacktestRun,
    run_authenticated_walk_forward_backtest_from_store,
)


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
        starting_cash,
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
