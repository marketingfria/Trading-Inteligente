from typing import Literal

from pydantic import BaseModel, ConfigDict


class SystemStatus(BaseModel):
    """Estado público del sistema; no implica que el motor esté operando."""

    model_config = ConfigDict(frozen=True)

    service: Literal["trading-inteligente"] = "trading-inteligente"
    status: Literal["STOPPED", "PAUSED", "ANALYZING", "PAPER_TRADING", "BLOCKED"]
    mode: Literal["PAPER"]
    live_trading_enabled: Literal[False] = False
    engine_connected: bool = False
    message: str
