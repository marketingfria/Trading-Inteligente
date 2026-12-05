from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RiskCheckRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    side: Literal["LONG", "SHORT"]
    equity: Decimal = Field(gt=0)
    entry_price: Decimal = Field(gt=0)
    stop_price: Decimal = Field(gt=0)

    @model_validator(mode="after")
    def validate_stop_direction(self):
        if self.side == "LONG" and self.stop_price >= self.entry_price:
            raise ValueError("Para LONG, el stop debe estar por debajo de la entrada.")
        if self.side == "SHORT" and self.stop_price <= self.entry_price:
            raise ValueError("Para SHORT, el stop debe estar por encima de la entrada.")
        return self


class RiskCheckResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    approved_for_simulation: Literal[False] = False
    risk_limit_percent: Decimal
    max_risk_amount: Decimal
    risk_per_unit: Decimal
    quantity_by_risk: Decimal
    max_position_notional: Decimal
    max_quantity_by_exposure: Decimal
    suggested_quantity: Decimal
    estimated_notional: Decimal
    leverage_allowed: Literal[False] = False
    message: str
