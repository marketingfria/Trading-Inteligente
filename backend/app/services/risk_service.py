from decimal import Decimal, ROUND_DOWN

from app.schemas.risk import RiskCheckRequest, RiskCheckResponse

RISK_LIMIT_PERCENT = Decimal("1.00")
MAX_EXPOSURE_PERCENT = Decimal("10.00")
HUNDRED = Decimal("100")
QUANTITY_PRECISION = Decimal("0.00000001")
MONEY_PRECISION = Decimal("0.01")


def _floor(value: Decimal, precision: Decimal) -> Decimal:
    return value.quantize(precision, rounding=ROUND_DOWN)


def calculate_position_size(request: RiskCheckRequest) -> RiskCheckResponse:
    """Calcula límites orientativos; no aprueba ni envía órdenes."""
    risk_per_unit = abs(request.entry_price - request.stop_price)
    risk_budget = _floor(request.equity * RISK_LIMIT_PERCENT / HUNDRED, MONEY_PRECISION)
    max_notional = _floor(request.equity * MAX_EXPOSURE_PERCENT / HUNDRED, MONEY_PRECISION)

    quantity_by_risk = _floor(risk_budget / risk_per_unit, QUANTITY_PRECISION)
    max_quantity_by_exposure = _floor(max_notional / request.entry_price, QUANTITY_PRECISION)
    suggested_quantity = min(quantity_by_risk, max_quantity_by_exposure)
    estimated_notional = _floor(suggested_quantity * request.entry_price, MONEY_PRECISION)

    return RiskCheckResponse(
        risk_limit_percent=RISK_LIMIT_PERCENT,
        max_risk_amount=risk_budget,
        risk_per_unit=risk_per_unit,
        quantity_by_risk=quantity_by_risk,
        max_position_notional=max_notional,
        max_quantity_by_exposure=max_quantity_by_exposure,
        suggested_quantity=suggested_quantity,
        estimated_notional=estimated_notional,
        message=(
            "Cálculo informativo. No crea una orden ni garantiza el precio de ejecución. "
            "La simulación seguirá bloqueada hasta integrar validación de cartera y costes."
        ),
    )
