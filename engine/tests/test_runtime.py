from trading_engine.runtime import EngineMode, EngineStatus, TradingEngine


def test_engine_starts_safely() -> None:
    snapshot = TradingEngine().snapshot()
    assert snapshot.mode is EngineMode.PAPER
    assert snapshot.status is EngineStatus.STOPPED
    assert snapshot.live_trading_enabled is False
    assert snapshot.connected is False


def test_core_runtime_import_does_not_load_backend_or_server_dependencies(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    engine_dir = Path(__file__).resolve().parents[1]
    script = """
import sys
from trading_engine.runtime import TradingEngine
snapshot = TradingEngine().snapshot()
assert snapshot.live_trading_enabled is False
assert snapshot.connected is False
assert "fastapi" not in sys.modules
assert "sqlalchemy" not in sys.modules
assert "app" not in sys.modules
"""
    environment = os.environ.copy()
    environment.pop("DATABASE_URL", None)

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=engine_dir,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_complete_engine_package_imports_without_backend_or_server(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    engine_dir = Path(__file__).resolve().parents[1]
    script = """
import importlib
import sys

modules = (
    "trading_engine.authenticated_walk_forward",
    "trading_engine.backtest",
    "trading_engine.binance_klines_pagination",
    "trading_engine.binance_ohlcv_ingestion",
    "trading_engine.metrics",
    "trading_engine.ohlcv",
    "trading_engine.reference_strategies",
    "trading_engine.replay_protection",
    "trading_engine.results",
    "trading_engine.runtime",
    "trading_engine.source_manifest",
    "trading_engine.trusted_keys",
    "trading_engine.validation",
    "trading_engine.walk_forward",
    "trading_engine.walk_forward_runner",
)
for module in modules:
    importlib.import_module(module)

for forbidden in ("fastapi", "sqlalchemy", "alembic", "uvicorn", "app"):
    assert forbidden not in sys.modules, f"Backend dependency leaked into engine: {forbidden}"
"""
    environment = os.environ.copy()
    environment.pop("DATABASE_URL", None)

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=engine_dir,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
