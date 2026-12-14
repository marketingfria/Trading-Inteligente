from datetime import datetime
from decimal import Decimal
from uuid import UUID
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RiskCheckRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    side: Literal["LONG", "SHORT"]
    entry_price: Decimal = Field(gt=0, max_digits=24, decimal_places=8)
    stop_price: Decimal = Field(gt=0, max_digits=24, decimal_places=8)
    # All cost inputs are round-trip estimates in basis points (1 bp = 0.01%).
    round_trip_fee_bps: Decimal = Field(default=Decimal("0"), ge=0, le=1000, max_digits=8, decimal_places=4)
    round_trip_spread_bps: Decimal = Field(default=Decimal("0"), ge=0, le=1000, max_digits=8, decimal_places=4)
    round_trip_slippage_bps: Decimal = Field(default=Decimal("0"), ge=0, le=1000, max_digits=8, decimal_places=4)

    @model_validator(mode="after")
    def validate_stop_direction(self):
        if self.side == "LONG" and self.stop_price >= self.entry_price:
            raise ValueError("Para LONG, el stop debe estar por debajo de la entrada.")
        if self.side == "SHORT" and self.stop_price <= self.entry_price:
            raise ValueError("Para SHORT, el stop debe estar por encima de la entrada.")
        return self


class RiskCheckResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    assessment_id: UUID | None = None
    created_at: datetime | None = None
    approved_for_simulation: Literal[False] = False
    ledger_cash_used: Decimal
    valuation_basis: Literal["LEDGER_CASH_ONLY"] = "LEDGER_CASH_ONLY"
    exposure_basis: Literal["RECORDED_POSITION_NOTIONAL"] = "RECORDED_POSITION_NOTIONAL"
    risk_limit_percent: Decimal
    max_risk_amount: Decimal
    risk_per_unit: Decimal
    estimated_cost_per_unit: Decimal
    quantity_by_risk: Decimal
    max_position_notional: Decimal
    existing_exposure: Decimal
    remaining_exposure_capacity: Decimal
    max_quantity_by_exposure: Decimal
    suggested_quantity: Decimal
    estimated_notional: Decimal
    estimated_stop_loss: Decimal
    estimated_total_cost: Decimal
    estimated_total_loss: Decimal
    leverage_allowed: Literal[False] = False
    message: str


class RiskAssessmentSummary(BaseModel):
    assessment_id: UUID
    decision: Literal["INFORMATIONAL_ONLY"]
    side: Literal["LONG", "SHORT"]
    suggested_quantity: Decimal
    estimated_total_loss: Decimal
    estimated_notional: Decimal
    created_at: datetime


class RiskAssessmentHistoryResponse(BaseModel):
    assessments: tuple[RiskAssessmentSummary, ...]
