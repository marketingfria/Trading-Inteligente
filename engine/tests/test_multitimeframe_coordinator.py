from copy import deepcopy
from datetime import datetime, timezone

import pytest

from trading_engine.technical_analysis_store import SQLiteTechnicalAnalysisStore
from trading_engine.multitimeframe_coordinator import (
    MultiTimeframeCoordinationError,
    coordinate_timeframes,
)


_INTERVALS = ("1m", "5m", "15m", "1h", "4h")


def _batch(direction="DOWN"):
    rows = []
    for interval in _INTERVALS:
        rows.append({
            "interval": interval,
            "symbol": "BTCUSDT",
            "status": "READY",
            "freshness_status": "FRESH",
            "age_ms": 1000,
            "last_close": "45000",
            "capture_id": "capture-1",
            "captured_at": "2026-12-15T03:00:00Z",
            "indicators": {
                "directional_structure": direction,
                "directional_pressure": direction,
                "rsi_14": "35",
                "adx_14": "25",
            },
        })
    return {
        "symbol": "BTCUSDT",
        "status": "READY",
        "capture_id": "capture-1",
        "captured_at": "2026-12-15T03:00:00Z",
        "intervals": tuple(rows),
    }


def test_uniform_bearish_context_is_descriptive_and_never_operational():
    result = coordinate_timeframes(_batch())
    assert result["context"] == "BEARISH"
    assert result["opportunity_15m"] == "ALIGNED"
    assert result["confirmation_5m"] == "ALIGNED"
    assert result["timing_1m"] == "ALIGNED"
    assert result["decision"] == "WAIT"
    assert result["strategy_evaluation_enabled"] is False
    assert result["execution_authorized"] is False


def test_uniform_bullish_context_is_descriptive_and_never_operational():
    result = coordinate_timeframes(_batch("UP"))
    assert result["context"] == "BULLISH"
    assert result["decision"] == "WAIT"


def test_rebound_on_one_minute_does_not_reverse_higher_timeframe_context():
    batch = _batch("DOWN")
    batch["intervals"][0]["indicators"]["directional_structure"] = "UP"
    batch["intervals"][0]["indicators"]["directional_pressure"] = "UP"
    result = coordinate_timeframes(batch)
    assert result["context"] == "BEARISH"
    assert result["timing_1m"] == "COUNTER_MOVE"
    assert result["decision"] == "WAIT"


def test_one_minute_opposing_pressure_is_counterpressure_not_a_reversal():
    batch = _batch("DOWN")
    batch["intervals"][0]["indicators"]["directional_pressure"] = "UP"
    result = coordinate_timeframes(batch)
    assert result["context"] == "BEARISH"
    assert result["timing_1m"] == "COUNTER_PRESSURE"
    assert result["decision"] == "WAIT"
    assert any("posible rebote o pausa" in reason for reason in result["reasons"])


def test_opposite_four_hour_and_one_hour_structures_are_conflict():
    batch = _batch("DOWN")
    batch["intervals"][3]["indicators"]["directional_structure"] = "UP"
    batch["intervals"][3]["indicators"]["directional_pressure"] = "UP"
    result = coordinate_timeframes(batch)
    assert result["context"] == "CONFLICT"
    assert result["opportunity_15m"] == "NOT_ASSESSED"
    assert result["decision"] == "WAIT"


def test_oversold_rsi_does_not_create_a_reversal_signal():
    batch = _batch("DOWN")
    batch["intervals"][2]["indicators"]["rsi_14"] = "24"
    result = coordinate_timeframes(batch)
    assert result["context"] == "BEARISH"
    assert result["decision"] == "WAIT"
    assert any("sobreventa" in reason for reason in result["reasons"])


@pytest.mark.parametrize("mutation", [
    lambda b: b.update(status="INCOMPLETE"),
    lambda b: b["intervals"][0].update(freshness_status="STALE"),
    lambda b: b["intervals"][0].update(capture_id="different"),
    lambda b: b["intervals"][0].update(symbol="ETHUSDT"),
    lambda b: b.update(intervals=b["intervals"][:-1]),
    lambda b: b["intervals"][0].update(age_ms=-1),
])
def test_incomplete_stale_or_uncorrelated_input_is_rejected(mutation):
    batch = deepcopy(_batch())
    mutation(batch)
    with pytest.raises(MultiTimeframeCoordinationError):
        coordinate_timeframes(batch)


def test_five_minute_disagreement_blocks_confirmation():
    batch = _batch("DOWN")
    batch["intervals"][1]["indicators"]["directional_pressure"] = "UP"
    result = coordinate_timeframes(batch)
    assert result["context"] == "BEARISH"
    assert result["confirmation_5m"] == "NOT_CONFIRMED"
    assert result["decision"] == "WAIT"


def test_fifteen_minute_adx_low_is_context_not_a_signal():
    batch = _batch("DOWN")
    batch["intervals"][2]["indicators"]["adx_14"] = "12"
    result = coordinate_timeframes(batch)
    assert result["decision"] == "WAIT"
    assert any("ADX 15m bajo" in reason for reason in result["reasons"])

@pytest.mark.parametrize(("path", "value"), [
    (("intervals", 0, "last_close"), "0"),
    (("intervals", 0, "last_close"), "-1"),
    (("intervals", 2, "indicators", "rsi_14"), "-0.1"),
    (("intervals", 2, "indicators", "rsi_14"), "100.1"),
    (("intervals", 2, "indicators", "adx_14"), "-0.1"),
    (("intervals", 2, "indicators", "adx_14"), "100.1"),
])
def test_invalid_price_or_oscillator_range_is_rejected(path, value):
    batch = deepcopy(_batch())
    target = batch
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(MultiTimeframeCoordinationError):
        coordinate_timeframes(batch)



def _persistable_snapshot(interval):
    return {
        "status": "READY",
        "symbol": "BTCUSDT",
        "interval": interval,
        "bar_count": 100,
        "last_closed_at": "2026-12-15T03:00:00Z",
        "last_close": "45000",
        "indicators": {
            "rsi_14": "35",
            "ema_12": "45001",
            "ema_26": "45002",
            "ema_50": "45003",
            "ema_200": "45004",
            "atr_14": "10",
            "di_plus_14": "8",
            "di_minus_14": "20",
            "dx_14": "42",
            "adx_14": "25",
            "bollinger_middle_20": "45000",
            "bollinger_upper_20_2": "45100",
            "bollinger_lower_20_2": "44900",
            "volume_base_last": "12",
            "volume_base_sma20_previous": "10",
            "relative_volume20": "1.2",
            "volume_status": "READY",
            "range_high20": "45100",
            "range_low20": "44900",
            "range_position": "INSIDE_PRIOR_RANGE",
            "atr_percent": "0.02",
            "bollinger_bandwidth_percent": "0.44",
            "directional_structure": "DOWN",
            "directional_pressure": "DOWN",
            "macd_12_26": "1",
            "macd_signal_9": "1",
            "macd_histogram": "0",
        },
        "recommendation": None,
        "strategy_evaluation_enabled": False,
        "execution_authorized": False,
    }


def test_coordinator_accepts_real_fresh_snapshot_batch_from_sqlite(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    store.save_batch(
        [_persistable_snapshot(interval) for interval in _INTERVALS],
        capture_id="sqlite-capture-001",
        captured_at="2026-12-15T03:00:30Z",
    )

    batch = store.snapshot_batch(
        "BTCUSDT",
        now=datetime(2026, 12, 15, 3, 1, tzinfo=timezone.utc),
    )

    assert batch["status"] == "READY"
    assert tuple(row["interval"] for row in batch["intervals"]) == _INTERVALS
    assert {row["freshness_status"] for row in batch["intervals"]} == {"FRESH"}

    result = coordinate_timeframes(batch)

    assert result["context"] == "BEARISH"
    assert result["opportunity_15m"] == "ALIGNED"
    assert result["confirmation_5m"] == "ALIGNED"
    assert result["timing_1m"] == "ALIGNED"
    assert result["decision"] == "WAIT"
    assert result["strategy_evaluation_enabled"] is False
    assert result["execution_authorized"] is False


def test_sideways_market_with_mixed_structure_stays_unclassified_and_waits():
    batch = _batch("MIXED")
    for row in batch["intervals"]:
        row["indicators"]["directional_pressure"] = "NEUTRAL"
    result = coordinate_timeframes(batch)
    assert result["context"] == "MIXED"
    assert result["opportunity_15m"] == "NOT_ASSESSED"
    assert result["confirmation_5m"] == "NOT_ASSESSED"
    assert result["timing_1m"] == "NOT_ASSESSED"
    assert result["decision"] == "WAIT"
    assert result["strategy_evaluation_enabled"] is False
    assert result["execution_authorized"] is False


def test_aligned_structure_without_higher_timeframe_pressure_is_not_trend():
    batch = _batch("UP")
    batch["intervals"][3]["indicators"]["directional_pressure"] = "NEUTRAL"
    result = coordinate_timeframes(batch)
    assert result["context"] == "MIXED"
    assert result["decision"] == "WAIT"


def test_lower_timeframe_contradictions_block_opportunity_and_confirmation():
    batch = _batch("DOWN")
    batch["intervals"][2]["indicators"]["directional_structure"] = "UP"
    batch["intervals"][2]["indicators"]["directional_pressure"] = "UP"
    batch["intervals"][1]["indicators"]["directional_structure"] = "UP"
    batch["intervals"][1]["indicators"]["directional_pressure"] = "UP"
    batch["intervals"][0]["indicators"]["directional_structure"] = "UP"
    batch["intervals"][0]["indicators"]["directional_pressure"] = "UP"
    result = coordinate_timeframes(batch)
    assert result["context"] == "BEARISH"
    assert result["opportunity_15m"] == "NOT_CONFIRMED"
    assert result["confirmation_5m"] == "NOT_CONFIRMED"
    assert result["timing_1m"] == "COUNTER_MOVE"
    assert result["decision"] == "WAIT"
