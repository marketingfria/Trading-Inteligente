from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, model_validator


class CreatePaperOrderRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    symbol: str = Field(min_length=2, max_length=32, pattern=r"^[A-Z0-9._-]+$")
    side: Literal["LONG", "SHORT"]
    trade_action: Literal["BUY", "SELL"]
    order_type: Literal["MARKET", "LIMIT"]
    quantity: Decimal = Field(gt=0, max_digits=24, decimal_places=8)
    stop_price: Decimal = Field(gt=0, max_digits=24, decimal_places=8)
    limit_price: Decimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=8)
    idempotency_key: str = Field(min_length=8, max_length=128)

    @model_validator(mode="after")
    def validate_order_prices(self):
        if self.trade_action != "BUY" or self.side != "LONG":
            raise ValueError("En esta fase Spot solo se admiten órdenes BUY + LONG.")
        if self.order_type == "LIMIT" and self.limit_price is None:
            raise ValueError("Una orden LIMIT requiere limit_price.")
        if self.order_type == "MARKET" and self.limit_price is not None:
            raise ValueError("Una orden MARKET no admite limit_price.")
        if self.limit_price is not None:
            if self.side == "LONG" and self.stop_price >= self.limit_price:
                raise ValueError("En LONG, stop_price debe ser inferior a limit_price.")
            if self.side == "SHORT" and self.stop_price <= self.limit_price:
                raise ValueError("En SHORT, stop_price debe ser superior a limit_price.")
        return self


class CancelPaperOrderRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    idempotency_key: str = Field(min_length=8, max_length=128)


class PaperOrderResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    order_id: UUID
    symbol: str
    side: Literal["LONG", "SHORT"]
    trade_action: Literal["BUY", "SELL"] | None = None
    order_type: Literal["MARKET", "LIMIT"]
    quantity: Decimal
    limit_price: Decimal | None
    stop_price: Decimal
    status: Literal["AWAITING_PRICE", "OPEN", "PARTIALLY_FILLED", "FILLED", "CANCELLED", "EXPIRED", "REJECTED"]
    risk_decision: Literal["NOT_EVALUATED"]
    created_at: datetime
    cancelled_at: datetime | None = None
    decision: Literal["CREATED", "ALREADY_CREATED", "CANCELLED", "ALREADY_CANCELLED"]
