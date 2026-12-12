from datetime import datetime, timezone

import pytest

from trading_engine.technical_analysis_store import (
    SQLiteTechnicalAnalysisStore,
    TechnicalAnalysisStoreError,
)


def _analysis(**changes):
    result = {
        "status": "READY",
        "symbol": "BTCUSDT",
        "interval": "1m",
        "bar_count": 100,
        "last_closed_at": "2026-01-01T00:01:00+00:00",
        "last_close": "65000.125",
        "indicators": {
            "rsi_14": "55.25",
            "ema_12": "64990.1",
            "ema_26": "64980.2",
            "ema_50": "64970.3",
            "ema_200": None,
            "atr_14": "125.5",
            "di_plus_14": "22.5",
            "di_minus_14": "8.5",
            "dx_14": "45.0",
            "adx_14": "31.25",
            "bollinger_middle_20": "65000",
            "bollinger_upper_20_2": "65200",
            "bollinger_lower_20_2": "64800",
            "volume_base_last": "12.5",
            "volume_base_sma20_previous": "10",
            "relative_volume20": "1.25",
            "volume_status": "READY",
            "range_high20": "65200",
            "range_low20": "64800",
            "range_position": "INSIDE_PRIOR_RANGE",
            "atr_percent": "0.1930769",
            "bollinger_bandwidth_percent": "0.6153846",
            "directional_structure": "UP",
            "directional_pressure": "UP",
            "macd_12_26": "9.9",
            "macd_signal_9": "8.8",
            "macd_histogram": "1.1",
        },
        "recommendation": None,
        "strategy_evaluation_enabled": False,
        "execution_authorized": False,
    }
    result.update(changes)
    return result


def test_saves_and_reopens_latest_analysis_from_local_sqlite(tmp_path):
    path = tmp_path / "paper.sqlite3"
    store = SQLiteTechnicalAnalysisStore(path)

    saved = store.save(_analysis())
    reopened = SQLiteTechnicalAnalysisStore(path).snapshot("BTCUSDT", "1m")

    assert saved["status"] == "READY"
    assert saved["indicators"]["rsi_14"] == "55.25"
    assert reopened is not None
    assert reopened["last_close"] == "65000.125"
    assert reopened["indicators"]["macd_histogram"] == "1.1"
    assert reopened["indicators"]["ema_50"] == "64970.3"
    assert reopened["indicators"]["ema_200"] is None
    assert reopened["indicators"]["atr_14"] == "125.5"
    assert reopened["indicators"]["di_plus_14"] == "22.5"
    assert reopened["indicators"]["di_minus_14"] == "8.5"
    assert reopened["indicators"]["dx_14"] == "45.0"
    assert reopened["indicators"]["adx_14"] == "31.25"
    assert reopened["indicators"]["bollinger_middle_20"] == "65000"
    assert reopened["indicators"]["bollinger_upper_20_2"] == "65200"
    assert reopened["indicators"]["bollinger_lower_20_2"] == "64800"
    assert reopened["indicators"]["volume_base_last"] == "12.5"
    assert reopened["indicators"]["volume_base_sma20_previous"] == "10"
    assert reopened["indicators"]["relative_volume20"] == "1.25"
    assert reopened["indicators"]["volume_status"] == "READY"
    assert reopened["indicators"]["range_high20"] == "65200"
    assert reopened["indicators"]["range_low20"] == "64800"
    assert reopened["indicators"]["range_position"] == "INSIDE_PRIOR_RANGE"
    assert reopened["indicators"]["atr_percent"] == "0.1930769"
    assert reopened["indicators"]["bollinger_bandwidth_percent"] == "0.6153846"
    assert reopened["indicators"]["directional_structure"] == "UP"
    assert reopened["indicators"]["directional_pressure"] == "UP"
    assert reopened["recommendation"] is None
    assert reopened["execution_authorized"] is False


def test_new_analysis_replaces_only_same_symbol_and_interval(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    store.save(_analysis())
    updated = _analysis(
        last_close="65100", bar_count=120,
        last_closed_at="2026-01-01T00:02:00+00:00",
    )
    saved = store.save(updated)

    assert saved["last_close"] == "65100"
    assert saved["bar_count"] == 120
    assert store.snapshot("BTCUSDT", "5m") is None


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "ERROR"},
        {"bar_count": 33},
        {"bar_count": 501},
        {"symbol": "BTC/USDT"},
        {"interval": "1mo"},
        {"last_close": "NaN"},
        {"indicators": {"rsi_14": "101"}},
        {"indicators": {**_analysis()["indicators"], "atr_14": "-1"}},
        {"indicators": {**_analysis()["indicators"], "adx_14": "100.1"}},
        {"indicators": {**_analysis()["indicators"], "di_plus_14": "-0.1"}},
        {"indicators": {**_analysis()["indicators"], "bollinger_middle_20": "NaN"}},
        {"indicators": {**_analysis()["indicators"], "bollinger_upper_20_2": None}},
        {"indicators": {**_analysis()["indicators"], "bollinger_lower_20_2": "65300"}},
    ],
)
def test_rejects_invalid_or_unready_analysis(changes, tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    with pytest.raises(TechnicalAnalysisStoreError):
        store.save(_analysis(**changes))
    assert store.snapshot("BTCUSDT", "1m") is None


def test_database_schema_is_version_twelve_and_analysis_is_durable(tmp_path):
    path = tmp_path / "paper.sqlite3"
    SQLiteTechnicalAnalysisStore(path).save(_analysis())
    import sqlite3
    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 14
        assert connection.execute(
            "SELECT COUNT(*) FROM paper_schema_migrations"
        ).fetchone()[0] == 14
        assert connection.execute(
            "SELECT COUNT(*) FROM market_analysis_latest"
        ).fetchone()[0] == 1


def test_older_or_duplicate_candle_snapshot_cannot_replace_newer_analysis(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    newest = _analysis(last_close="66000", last_closed_at="2026-01-01T00:05:00+00:00")
    older = _analysis(last_close="64000", last_closed_at="2026-01-01T00:04:00+00:00")
    store.save(newest)

    saved_older = store.save(older)
    saved_duplicate = store.save(newest)
    current = store.snapshot("BTCUSDT", "1m")

    assert saved_older["last_close"] == "66000"
    assert saved_duplicate["last_close"] == "66000"
    assert current["last_closed_at"] == "2026-01-01T00:05:00Z"
    assert current["last_close"] == "66000"


def test_snapshot_reports_freshness_using_interval_aware_age(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    store.save(_analysis(last_closed_at="2026-01-01T00:01:00+00:00"))

    fresh = store.snapshot(
        "BTCUSDT", "1m",
        now=datetime(2026, 1, 1, 0, 2, 0, tzinfo=timezone.utc),
    )
    stale = store.snapshot(
        "BTCUSDT", "1m",
        now=datetime(2026, 1, 1, 0, 3, 10, tzinfo=timezone.utc),
    )
    future = store.snapshot(
        "BTCUSDT", "1m",
        now=datetime(2026, 1, 1, 0, 0, 50, tzinfo=timezone.utc),
    )

    assert fresh["freshness_status"] == "FRESH"
    assert fresh["age_ms"] == 60_000
    assert fresh["freshness_limit_ms"] == 125_000
    assert stale["freshness_status"] == "STALE"
    assert stale["age_ms"] == 130_000
    assert future["freshness_status"] == "STALE"
    assert future["age_ms"] == -10_000


def test_reopened_old_analysis_is_marked_stale_not_deleted(tmp_path):
    path = tmp_path / "paper.sqlite3"
    SQLiteTechnicalAnalysisStore(path).save(
        _analysis(last_closed_at="2026-01-01T00:01:00+00:00")
    )

    reopened = SQLiteTechnicalAnalysisStore(path).snapshot(
        "BTCUSDT", "1m",
        now=datetime(2026, 1, 1, 0, 10, 0, tzinfo=timezone.utc),
    )

    assert reopened["freshness_status"] == "STALE"
    assert reopened["last_close"] == "65000.125"
    assert reopened["indicators"]["rsi_14"] == "55.25"


def test_snapshot_rejects_naive_clock_for_freshness(tmp_path):
    store = SQLiteTechnicalAnalysisStore(tmp_path / "paper.sqlite3")
    store.save(_analysis())
    with pytest.raises(TechnicalAnalysisStoreError, match="zona horaria"):
        store.snapshot("BTCUSDT", "1m", now=datetime(2026, 1, 1))
