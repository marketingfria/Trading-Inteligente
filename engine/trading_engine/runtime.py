from dataclasses import dataclass
from enum import StrEnum


class EngineMode(StrEnum):
    PAPER = "PAPER"


class EngineStatus(StrEnum):
    STOPPED = "STOPPED"
    PAUSED = "PAUSED"
    ANALYZING = "ANALYZING"
    PAPER_TRADING = "PAPER_TRADING"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True, slots=True)
class EngineSnapshot:
    mode: EngineMode
    status: EngineStatus
    live_trading_enabled: bool
    connected: bool


class TradingEngine:
    """Esqueleto seguro: no recibe datos ni genera órdenes en esta fase."""

    def snapshot(self) -> EngineSnapshot:
        return EngineSnapshot(
            mode=EngineMode.PAPER,
            status=EngineStatus.STOPPED,
            live_trading_enabled=False,
            connected=False,
        )
