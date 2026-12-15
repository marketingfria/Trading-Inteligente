from datetime import datetime, timedelta, timezone
from decimal import Decimal, localcontext

import pytest

from trading_engine.ohlcv import OHLCVBar, validate_ohlcv_dataset
from trading_engine.technical_indicators import (
    TechnicalIndicatorError,
    _adx_wilder,
    _bollinger_bands,
    _decimal_text,
    calculate_technical_indicators,
)


UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)


def _dataset(closes):
    bars = []
    for index, close in enumerate(closes):
        opened = START + timedelta(minutes=index)
        value = Decimal(str(close))
        bars.append(OHLCVBar(
            symbol="BTCUSDT",
            interval="1m",
            open_time=opened,
            close_time=opened + timedelta(minutes=1) - timedelta(milliseconds=1),
            open=value,
            high=value + Decimal("1"),
            low=value - Decimal("1"),
            close=value,
            volume=Decimal("1"),
            source="BINANCE_SPOT",
            ingested_at=START + timedelta(minutes=len(closes), seconds=1),
        ))
    return validate_ohlcv_dataset(
        bars,
        requested_start=START,
        requested_end=START + timedelta(minutes=len(closes)),
        captured_at=START + timedelta(minutes=len(closes), seconds=2),
    )


def test_calculates_indicators_from_closed_contiguous_bars_without_signal():
    result = calculate_technical_indicators(_dataset([100 + i for i in range(40)]))
    assert result["status"] == "READY"
    assert result["bar_count"] == 40
    assert Decimal(result["indicators"]["rsi_14"]) == Decimal("100")
    assert result["indicators"]["ema_12"]
    assert result["indicators"]["ema_26"]
    assert result["indicators"]["ema_50"] is None
    assert result["indicators"]["ema_200"] is None
    assert Decimal(result["indicators"]["atr_14"]) == Decimal("2")
    assert result["indicators"]["macd_12_26"]
    assert result["recommendation"] is None
    assert result["strategy_evaluation_enabled"] is False
    assert result["execution_authorized"] is False
    assert result["indicators"]["volume_base_last"] == "1"
    assert result["indicators"]["volume_base_sma20_previous"] == "1"
    assert result["indicators"]["relative_volume20"] == "1"
    assert result["indicators"]["volume_status"] == "READY"
    assert result["indicators"]["range_position"] == "INSIDE_PRIOR_RANGE"


def test_rsi_is_zero_for_a_strictly_falling_series():
    result = calculate_technical_indicators(_dataset([200 - i for i in range(40)]))
    assert Decimal(result["indicators"]["rsi_14"]) == Decimal("0")


def test_rsi_is_fifty_for_a_flat_series():
    result = calculate_technical_indicators(_dataset([100 for _ in range(40)]))
    assert Decimal(result["indicators"]["rsi_14"]) == Decimal("50")


def test_rejects_insufficient_history_for_macd_signal_warmup():
    with pytest.raises(TechnicalIndicatorError, match="34 velas"):
        calculate_technical_indicators(_dataset([100 + i for i in range(33)]))


def test_rejects_gapped_history_even_if_dataset_object_is_constructed():
    from trading_engine.ohlcv import ValidatedDataset
    dataset = _dataset([100 + i for i in range(40)])
    bars = list(dataset.bars)
    bars[20] = OHLCVBar(
        symbol="BTCUSDT",
        interval="1m",
        open_time=bars[20].open_time + timedelta(minutes=1),
        close_time=bars[20].close_time + timedelta(minutes=1),
        open=bars[20].open,
        high=bars[20].high,
        low=bars[20].low,
        close=bars[20].close,
        volume=bars[20].volume,
        source="BINANCE_SPOT",
        ingested_at=bars[20].ingested_at,
    )
    with pytest.raises(TechnicalIndicatorError, match="continuo"):
        calculate_technical_indicators(ValidatedDataset(bars=tuple(bars), manifest=dataset.manifest))



@pytest.mark.parametrize("count,ema50_ready,ema200_ready", [
    (49, False, False),
    (50, True, False),
    (199, True, False),
    (200, True, True),
    (500, True, True),
])
def test_ema50_ema200_warmup_boundaries_and_atr_are_deterministic(
    count, ema50_ready, ema200_ready
):
    result = calculate_technical_indicators(_dataset([100 + i for i in range(count)]))
    indicators = result["indicators"]
    assert (indicators["ema_50"] is not None) is ema50_ready
    assert (indicators["ema_200"] is not None) is ema200_ready
    assert Decimal(indicators["atr_14"]) == Decimal("2")
    assert result["recommendation"] is None
    assert result["strategy_evaluation_enabled"] is False
    assert result["execution_authorized"] is False


@pytest.mark.parametrize("count,adx_ready", [(27, False), (28, True)])
def test_adx14_exact_warmup_boundary(count, adx_ready):
    plus_di, minus_di, dx, adx = _adx_wilder(_dataset([100 + i for i in range(count)]).bars)
    assert plus_di is not None
    assert minus_di == Decimal("0")
    assert dx == Decimal("100")
    assert (adx is not None) is adx_ready
    if adx_ready:
        assert adx == Decimal("100")


def test_adx14_distinguishes_rising_falling_and_flat_markets():
    rising = _adx_wilder(_dataset([100 + i for i in range(40)]).bars)
    falling = _adx_wilder(_dataset([200 - i for i in range(40)]).bars)
    flat = _adx_wilder(_dataset([100 for _ in range(40)]).bars)

    assert rising[0] > 0 and rising[1] == 0 and rising[3] == Decimal("100")
    assert falling[0] == 0 and falling[1] > 0 and falling[3] == Decimal("100")
    assert flat[0] == 0 and flat[1] == 0 and flat[2] == 0 and flat[3] == 0


def test_calculated_adx_fields_are_bounded_and_do_not_enable_strategy():
    result = calculate_technical_indicators(_dataset([100 + i for i in range(40)]))
    indicators = result["indicators"]
    assert Decimal(indicators["di_plus_14"]) > 0
    assert Decimal(indicators["di_minus_14"]) == 0
    assert Decimal(indicators["dx_14"]) == 100
    assert Decimal(indicators["adx_14"]) == 100
    assert result["recommendation"] is None
    assert result["strategy_evaluation_enabled"] is False
    assert result["execution_authorized"] is False

@pytest.mark.parametrize("count,ready", [(19, False), (20, True)])
def test_bollinger20_warmup_boundary(count, ready):
    closes = [Decimal(index) for index in range(1, count + 1)]
    middle, upper, lower = _bollinger_bands(closes)
    assert (middle is not None) is ready
    assert (upper is not None) is ready
    assert (lower is not None) is ready


def test_bollinger20_uses_population_deviation_and_symmetric_bands():
    closes = [Decimal(index) for index in range(1, 21)]
    middle, upper, lower = _bollinger_bands(closes)
    expected_middle = Decimal("10.5")
    expected_deviation = Decimal("33.25").sqrt()
    assert middle == expected_middle
    assert upper == expected_middle + Decimal("2") * expected_deviation
    assert lower == expected_middle - Decimal("2") * expected_deviation
    assert upper - middle == middle - lower


def test_bollinger20_flat_series_has_zero_width():
    closes = [Decimal("100")] * 20
    assert _bollinger_bands(closes) == (Decimal("100"), Decimal("100"), Decimal("100"))


def test_bollinger_precision_is_independent_of_global_decimal_context():
    closes = [Decimal(index) for index in range(1, 21)]
    expected = _bollinger_bands(closes)
    with localcontext() as context:
        context.prec = 6
        assert _bollinger_bands(closes) == expected


def test_bollinger_fields_are_included_without_enabling_strategy():
    result = calculate_technical_indicators(_dataset([100 + i for i in range(40)]))
    indicators = result["indicators"]
    assert Decimal(indicators["bollinger_middle_20"]) == Decimal("29.5") + Decimal("100")
    assert Decimal(indicators["bollinger_upper_20_2"]) > Decimal(indicators["bollinger_middle_20"])
    assert Decimal(indicators["bollinger_lower_20_2"]) < Decimal(indicators["bollinger_middle_20"])
    assert result["recommendation"] is None
    assert result["strategy_evaluation_enabled"] is False
    assert result["execution_authorized"] is False



def test_indicator_decimal_format_preserves_precision_under_low_context():
    value = Decimal("123.123456789123456789")
    with localcontext() as context:
        context.prec = 6
        assert _decimal_text(value) == "123.123456789123456789"



def test_all_technical_indicators_are_independent_of_callers_decimal_context():
    dataset = _dataset([Decimal("100") + Decimal(index) / Decimal("7") for index in range(500)])
    expected = calculate_technical_indicators(dataset)

    with localcontext() as context:
        context.prec = 6
        actual = calculate_technical_indicators(dataset)

    assert actual == expected



def test_derived_market_context_metrics_and_warmup_are_descriptive():
    result = calculate_technical_indicators(_dataset([Decimal("100") + Decimal(i) for i in range(500)]))
    metrics = result["indicators"]
    assert Decimal(metrics["atr_percent"]) > 0
    assert Decimal(metrics["bollinger_bandwidth_percent"]) >= 0
    assert metrics["directional_structure"] in {"UP", "DOWN", "MIXED"}
    assert metrics["directional_pressure"] in {"UP", "DOWN", "NEUTRAL"}
    assert result["recommendation"] is None
    assert result["execution_authorized"] is False


def test_derived_market_context_reports_unavailable_ema_structure_during_warmup():
    result = calculate_technical_indicators(_dataset([Decimal("100") + Decimal(i) for i in range(100)]))
    assert result["indicators"]["directional_structure"] == "UNAVAILABLE"
    assert result["indicators"]["bollinger_bandwidth_percent"] is not None



def test_adx_zero_true_range_returns_zero_directional_values():
    bars = []
    for index in range(28):
        opened = START + timedelta(minutes=index)
        bars.append(OHLCVBar(
            symbol="BTCUSDT",
            interval="1m",
            open_time=opened,
            close_time=opened + timedelta(minutes=1) - timedelta(milliseconds=1),
            open=Decimal("100"),
            high=Decimal("100"),
            low=Decimal("100"),
            close=Decimal("100"),
            volume=Decimal("1"),
            source="BINANCE_SPOT",
            ingested_at=START + timedelta(minutes=29),
        ))

    plus_di, minus_di, dx, adx = _adx_wilder(tuple(bars))
    assert plus_di == Decimal("0")
    assert minus_di == Decimal("0")
    assert dx == Decimal("0")
    assert adx == Decimal("0")


def test_directional_structure_and_pressure_match_rising_falling_and_flat_series():
    rising = calculate_technical_indicators(
        _dataset([Decimal("100") + index for index in range(250)])
    )["indicators"]
    falling = calculate_technical_indicators(
        _dataset([Decimal("400") - index for index in range(250)])
    )["indicators"]
    flat = calculate_technical_indicators(
        _dataset([Decimal("100")] * 250)
    )["indicators"]

    assert rising["directional_structure"] == "UP"
    assert rising["directional_pressure"] == "UP"
    assert falling["directional_structure"] == "DOWN"
    assert falling["directional_pressure"] == "DOWN"
    assert flat["directional_structure"] == "MIXED"
    assert flat["directional_pressure"] == "NEUTRAL"
