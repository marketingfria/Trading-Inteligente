from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict


class ReconciliationIssue(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    description: str


class ReconciliationResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: Literal["CONSISTENT", "INCONSISTENT"]
    portfolio_id: str
    currency: Literal["USDT"]
    ledger_entries: int
    initial_balance: Decimal
    calculated_balance: Decimal
    active_reserved_cash: Decimal
    available_cash: Decimal
    issues: tuple[ReconciliationIssue, ...]
