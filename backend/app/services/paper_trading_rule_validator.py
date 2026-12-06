"""Pure Decimal validator for LIMIT LONG paper orders against approved market filters."""
from dataclasses import dataclass
from decimal import Decimal

from app.db.models import PaperOrderModel
from app.services.paper_trading_rule_approval_service import TradingRuleSnapshot


class TradingRuleValidationError(Exception):
    """Base class for deterministic market-filter rejections."""


class TradingRulePriceTickError(TradingRuleValidationError):
    pass


class TradingRuleQuantityStepError(TradingRuleValidationError):
    pass


class TradingRuleQuantityBoundsError(TradingRuleValidationError):
    pass


class TradingRuleMinimumNotionalError(TradingRuleValidationError):
    pass


@dataclass(frozen=True)
class TradingRuleValidationResult:
    symbol: str
    rule_version: int
    quantity: Decimal
    limit_price: Decimal
    notional: Decimal


class PaperTradingRuleValidator:
    """Validate persisted order values without rounding or mutating the order."""

    def validate(
        self, order: PaperOrderModel, rule: TradingRuleSnapshot
    ) -> TradingRuleValidationResult:
        if (
            order.side != "LONG"
            or order.order_type != "LIMIT"
            or order.status != "AWAITING_PRICE"
            or order.limit_price is None
            or not order.symbol.endswith("USDT")
            or order.symbol != rule.symbol
            or rule.quote_currency != "USDT"
            or rule.status != "APPROVED"
            or rule.validation_status != "VALIDATED"
        ):
            raise TradingRuleValidationError("La orden o la regla no pertenecen al alcance LIMIT LONG USDT.")

        quantity = order.quantity
        price = order.limit_price
        if (
            not isinstance(quantity, Decimal)
            or not isinstance(price, Decimal)
            or not quantity.is_finite()
            or not price.is_finite()
            or quantity <= 0
            or price <= 0
        ):
            raise TradingRuleValidationError("Cantidad y precio deben ser Decimal finitos y positivos.")

        if quantity % rule.step_size != 0:
            raise TradingRuleQuantityStepError("La cantidad no respeta step_size.")
        if price % rule.tick_size != 0:
            raise TradingRulePriceTickError("El precio no respeta tick_size.")
        if quantity < rule.min_quantity or quantity > rule.max_quantity:
            raise TradingRuleQuantityBoundsError("La cantidad está fuera de los límites permitidos.")

        notional = quantity * price
        if notional < rule.min_notional:
            raise TradingRuleMinimumNotionalError("El nominal está por debajo de min_notional.")

        return TradingRuleValidationResult(
            symbol=order.symbol,
            rule_version=rule.version,
            quantity=quantity,
            limit_price=price,
            notional=notional,
        )


paper_trading_rule_validator = PaperTradingRuleValidator()
