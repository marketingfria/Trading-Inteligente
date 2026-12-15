from trading_engine.multitimeframe_coordinator import coordinate_timeframes


def test_lateral_market_remains_mixed_and_never_creates_a_trade_decision():
    intervals = ("1m", "5m", "15m", "1h", "4h")
    rows = []
    for interval in intervals:
        rows.append({
            "interval": interval,
            "symbol": "BTCUSDT",
            "status": "READY",
            "freshness_status": "FRESH",
            "age_ms": 1000,
            "last_close": "45000",
            "capture_id": "sideways-capture",
            "captured_at": "2026-12-15T03:00:00Z",
            "indicators": {
                "directional_structure": "MIXED",
                "directional_pressure": "NEUTRAL",
                "rsi_14": "50",
                "adx_14": "15",
            },
        })

    result = coordinate_timeframes({
        "symbol": "BTCUSDT",
        "status": "READY",
        "capture_id": "sideways-capture",
        "captured_at": "2026-12-15T03:00:00Z",
        "intervals": tuple(rows),
    })

    assert result["context"] == "MIXED"
    assert result["opportunity_15m"] == "NOT_ASSESSED"
    assert result["confirmation_5m"] == "NOT_ASSESSED"
    assert result["timing_1m"] == "NOT_ASSESSED"
    assert result["decision"] == "WAIT"
    assert result["strategy_evaluation_enabled"] is False
    assert result["execution_authorized"] is False
    assert any("fuerza direccional limitada" in reason for reason in result["reasons"])
