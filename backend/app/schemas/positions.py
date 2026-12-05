from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.risk import RiskCheckRequest


class OpenPaperPositionRequest(RiskCheckRequest):
    model_config = ConfigDict(frozen=True)

    symbol: str = Field(min_length=2, max_length=32, pattern=r"^[A-Z0-9._-]+$")
    quantity: Decimal = Field(gt=0, max_digits=24, decimal_places=8)
    idempotency_key: str = Field(min_length=8, max_length=128)


class ClosePaperPositionRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    idempotency_key: str = Field(min_length=8, max_length=128)


class PaperPositionResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    position_id: UUID
    symbol: str
    side: Literal["LONG", "SHORT"]
    quantity: Decimal
    entry_price: Decimal
    stop_price: Decimal
    notional_usdt: Decimal
    status: Literal["OPEN", "CLOSED"]
    opened_at: datetime
    closed_at: datetime | None = None
    risk_assessment_id: UUID | None = None
    decision: Literal["OPENED", "ALREADY_OPEN", "CLOSED", "ALREADY_CLOSED"]
