from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CreatePortfolioRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    initial_balance: Decimal = Field(default=Decimal("1000.00"), gt=0, le=Decimal("1000000000"))
    currency: Literal["USDT"] = "USDT"


class LedgerEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    entry_type: Literal["INITIAL_DEPOSIT"]
    amount: Decimal
    currency: Literal["USDT"]
    description: str
    created_at: datetime


class PortfolioResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    currency: Literal["USDT"]
    initial_balance: Decimal
    available_balance: Decimal
    ledger: tuple[LedgerEntry, ...]
    persistence: Literal["POSTGRESQL", "SQLITE_LOCAL"]
