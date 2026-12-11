from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CreatePortfolioRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    initial_balance: Decimal = Field(default=Decimal("1000.00"), gt=0, le=Decimal("1000000000"), max_digits=24, decimal_places=8)
    currency: Literal["USDT"] = "USDT"


class LedgerMovementRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    amount: Decimal = Field(gt=0, le=Decimal("1000000000"), max_digits=24, decimal_places=8)
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    description: str = Field(default="Movimiento de cartera virtual", min_length=1, max_length=240)


class LedgerEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    entry_type: Literal["INITIAL_DEPOSIT", "DEPOSIT", "WITHDRAWAL", "PAPER_BUY_SETTLEMENT"]
    amount: Decimal
    currency: Literal["USDT"]
    description: str
    created_at: datetime


class PortfolioResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    currency: Literal["USDT"]
    initial_balance: Decimal
    ledger_balance: Decimal
    reserved_cash: Decimal
    available_balance: Decimal
    ledger: tuple[LedgerEntry, ...]
    persistence: Literal["POSTGRESQL", "SQLITE_LOCAL"]
