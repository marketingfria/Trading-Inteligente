from trading_engine.runtime import EngineMode, EngineStatus, TradingEngine


def test_engine_starts_safely() -> None:
    snapshot = TradingEngine().snapshot()
    assert snapshot.mode is EngineMode.PAPER
    assert snapshot.status is EngineStatus.STOPPED
    assert snapshot.live_trading_enabled is False
    assert snapshot.connected is False
