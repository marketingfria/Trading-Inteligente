from decimal import Decimal, ROUND_DOWN, ROUND_UP

from app.schemas.risk import RiskCheckRequest, RiskCheckResponse

RISK_LIMIT_PERCENT = Decimal("1.00")
MAX_EXPOSURE_PERCENT = Decimal("10.00")
HUNDRED = Decimal("100")
BASIS_POINTS = Decimal("10000")
QUANTITY_PRECISION = Decimal("0.00000001")
MONEY_PRECISION = Decimal("0.01")


def _floor(value: Decimal, precision: Decimal) -> Decimal:
    return value.quantize(precision, rounding=ROUND_DOWN)


def _ceil(value: Decimal, precision: Decimal) -> Decimal:
    return value.quantize(precision, rounding=ROUND_UP)


def calculate_position_size(request: RiskCheckRequest) -> RiskCheckResponse:
    """Calcula tamaño indicativo incluyendo costes y exposición ya utilizada."""
    risk_per_unit = abs(request.entry_price - request.stop_price)
    cost_bps = (
        request.round_trip_fee_bps
        + request.round_trip_spread_bps
        + request.round_trip_slippage_bps
    )
    estimated_cost_per_unit = request.entry_price * cost_bps / BASIS_POINTS
    risk_and_cost_per_unit = risk_per_unit + estimated_cost_per_unit

    risk_budget = _floor(request.equity * RISK_LIMIT_PERCENT / HUNDRED, MONEY_PRECISION)
    max_notional = _floor(request.equity * MAX_EXPOSURE_PERCENT / HUNDRED, MONEY_PRECISION)
    remaining_exposure = max(Decimal("0"), max_notional - request.existing_exposure)

    quantity_by_risk = _floor(risk_budget / risk_and_cost_per_unit, QUANTITY_PRECISION)
    max_quantity_by_exposure = _floor(remaining_exposure / request.entry_price, QUANTITY_PRECISION)
    suggested_quantity = min(quantity_by_risk, max_quantity_by_exposure)

    estimated_notional = _floor(suggested_quantity * request.entry_price, MONEY_PRECISION)
    estimated_stop_loss = _ceil(suggested_quantity * risk_per_unit, MONEY_PRECISION)
    estimated_total_cost = _ceil(suggested_quantity * estimated_cost_per_unit, MONEY_PRECISION)
    estimated_total_loss = _ceil(
        suggested_quantity * (risk_per_unit + estimated_cost_per_unit), MONEY_PRECISION
    )

    return RiskCheckResponse(
        risk_limit_percent=RISK_LIMIT_PERCENT,
        max_risk_amount=risk_budget,
        risk_per_unit=risk_per_unit,
        estimated_cost_per_unit=estimated_cost_per_unit,
        quantity_by_risk=quantity_by_risk,
        max_position_notional=max_notional,
        existing_exposure=request.existing_exposure,
        remaining_exposure_capacity=remaining_exposure,
        max_quantity_by_exposure=max_quantity_by_exposure,
        suggested_quantity=suggested_quantity,
        estimated_notional=estimated_notional,
        estimated_stop_loss=estimated_stop_loss,
        estimated_total_cost=estimated_total_cost,
        estimated_total_loss=estimated_total_loss,
        message=(
            "Cálculo informativo con costes estimados de ida y vuelta y exposición existente. "
            "Los costes reales pueden diferir. No crea una orden ni aprueba ejecución."
        ),
    )
