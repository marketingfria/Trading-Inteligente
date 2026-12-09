"""Pure Decimal validator for LIMIT LONG paper orders against approved market filters."""
from dataclasses import dataclass
from decimal import Decimal

from app.db.models import PaperOrderModel
from app.services.paper_trading_rule_approval_service import TradingRuleSnapshot


class TradingRuleValidationError(Exception):
    """Base class for deterministic market-filter rejections."""


class TradingRulePriceTickError(TradingRuleValidationError):
    pass


class TradingRulePriceBoundsError(TradingRuleValidationError):
    pass


class TradingRuleQuantityStepError(TradingRuleValidationError):
    pass


class TradingRuleQuantityBoundsError(TradingRuleValidationError):
    pass


class TradingRuleMinimumNotionalError(TradingRuleValidationError):
    pass


class TradingRulePercentPriceNotIntegratedError(TradingRuleValidationError):
    """Dynamic PERCENT_PRICE is not yet part of reservation validation."""
    pass


@dataclass(frozen=True)
class TradingRuleValidationResult:
    symbol: str
    base_asset: str
    quote_asset: str
    rule_version: int
    quantity: Decimal
    limit_price: Decimal
    notional: Decimal


class PaperTradingRuleValidator:
    """Validate persisted order values without rounding or mutating the order."""

    def validate(
        self, order: PaperOrderModel, rule: TradingRuleSnapshot, *,
        percent_price_validated: bool = False,
    ) -> TradingRuleValidationResult:
        if (
            order.side != "LONG"
            or order.order_type != "LIMIT"
            or order.status != "AWAITING_PRICE"
            or order.limit_price is None
            or order.symbol != rule.symbol
            or rule.quote_currency != "USDT"
            or not rule.base_asset
            or rule.base_asset == rule.quote_currency
            or rule.status != "APPROVED"
            or rule.validation_status != "VALIDATED"
        ):
            raise TradingRuleValidationError("La orden o la regla no pertenecen al alcance LIMIT LONG USDT.")

        if not percent_price_validated and any(value is not None for value in (
            rule.percent_price_multiplier_up,
            rule.percent_price_multiplier_down,
            rule.percent_price_avg_price_mins,
        )):
            raise TradingRulePercentPriceNotIntegratedError(
                "PERCENT_PRICE aún no está integrado en la validación de reservas."
            )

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

        if rule.min_price is None or rule.max_price is None:
            raise TradingRulePriceBoundsError("La regla no contiene límites PRICE_FILTER verificables.")
        if (rule.min_price > 0 and price < rule.min_price) or (rule.max_price > 0 and price > rule.max_price):
            raise TradingRulePriceBoundsError("El precio está fuera de min_price/max_price.")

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
            base_asset=rule.base_asset,
            quote_asset=rule.quote_currency,
            rule_version=rule.version,
            quantity=quantity,
            limit_price=price,
            notional=notional,
        )


paper_trading_rule_validator = PaperTradingRuleValidator()
