from trading_engine.market_analysis import evaluate_market_data_readiness


def _snapshot():
    return {
        "latest_quote": {
            "status": "FRESH",
            "age_ms": 120,
            "bid": "65000.10",
            "ask": "65000.20",
            "last": "65000.15",
        },
        "feed_health": {"status": "FRESH"},
    }


def test_fresh_valid_quote_is_data_ready_but_never_a_recommendation():
    result = evaluate_market_data_readiness(_snapshot())
    assert result["status"] == "DATA_READY"
    assert result["can_evaluate_strategy"] is False
    assert result["recommendation"] is None
    assert result["execution_authorized"] is False
    assert result["reason_codes"] == []


def test_missing_quote_blocks_analysis():
    result = evaluate_market_data_readiness({
        "latest_quote": None,
        "feed_health": {"status": "NOT_CONNECTED"},
    })
    assert result["status"] == "BLOCKED"
    assert "NO_VALID_QUOTE" in result["reason_codes"]
    assert "FEED_NOT_HEALTHY" in result["reason_codes"]


def test_stale_quote_blocks_analysis_even_if_feed_health_says_fresh():
    snapshot = _snapshot()
    snapshot["latest_quote"]["status"] = "STALE"
    snapshot["latest_quote"]["age_ms"] = 15001
    result = evaluate_market_data_readiness(snapshot)
    assert result["status"] == "BLOCKED"
    assert "QUOTE_NOT_FRESH" in result["reason_codes"]
    assert "QUOTE_AGE_OUT_OF_RANGE" in result["reason_codes"]


def test_recent_quote_is_still_blocked_after_feed_error():
    snapshot = _snapshot()
    snapshot["feed_health"]["status"] = "ERROR"
    result = evaluate_market_data_readiness(snapshot)
    assert result["status"] == "BLOCKED"
    assert "FEED_NOT_HEALTHY" in result["reason_codes"]


def test_invalid_or_crossed_prices_block_analysis():
    snapshot = _snapshot()
    snapshot["latest_quote"]["bid"] = "65001"
    result = evaluate_market_data_readiness(snapshot)
    assert "CROSSED_MARKET" in evaluate_market_data_readiness(snapshot)["reason_codes"]
    snapshot["latest_quote"]["bid"] = "NaN"
    assert "INVALID_PRICE" in evaluate_market_data_readiness(snapshot)["reason_codes"]
