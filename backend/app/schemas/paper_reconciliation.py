from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict


class PaperReconciliationIssue(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    reference: str
    description: str


class PaperReconciliationReport(BaseModel):
    """Read-only audit result; this report is not an execution authorization."""

    model_config = ConfigDict(frozen=True)

    status: Literal["CONSISTENT", "INCONSISTENT"]
    contract_version: Literal["1"]
    portfolio_id: str
    captured_at: datetime
    ledger_entries_checked: int
    fills_checked: int
    asset_movements_checked: int
    reservations_checked: int
    reservation_movements_checked: int
    issues: tuple[PaperReconciliationIssue, ...]
