import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.services.authenticated_backtest_service import AuthenticatedBacktestService
from app.services.binance_historical_ingestion import BinanceHistoricalIngestionService
from app.services.binance_historical_klines import BinanceHistoricalKlineClient
from app.services.historical_dataset_persistence import HistoricalDatasetPersistenceService
from trading_engine.backtest import BacktestError, CostModel
from trading_engine.replay_protection import SQLiteReplayProtectionStore
from trading_engine.trusted_keys import SQLiteTrustedKeyStore


UTC = timezone.utc
START = datetime(2026, 2, 1, tzinfo=UTC)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _ms(value):
    delta = value - EPOCH
    return delta.days * 86_400_000 + delta.seconds * 1000


def _candle(open_at):
    timestamp = _ms(open_at)
    return [
        timestamp, "100.00000001", "101.00000001", "99.00000001",
        "100.50000001", "1.25000001", timestamp + 59_999,
        "125.62500001", 12, "0.62500001", "62.81250001", "0",
    ]


def _persisted_ingestion():
    requested_end = START + timedelta(minutes=30)
    captured = requested_end
    raw_pages = json.dumps([
        _candle(START + timedelta(minutes=index))
        for index in range(30)
    ]).encode()
    client = BinanceHistoricalKlineClient(
        transport=lambda params, timeout: raw_pages
    )
    private_key = Ed25519PrivateKey.generate()
    key_id = "authenticated-backtest-test-key"
    ingestion = BinanceHistoricalIngestionService(
        client,
        key_id=key_id,
        signing_key=private_key,
    ).ingest(
        symbol="BTCUSDT",
        interval="1m",
        requested_start=START,
        requested_end=requested_end,
        captured_at=captured,
        issued_at=captured + timedelta(seconds=1),
        manifest_id="manifest-persisted-backtest-01",
        ingestion_id="ingestion-persisted-backtest-01",
    )
    return ingestion, private_key, key_id


class FittedNoSignal:
    def generate_signal(self, bar, *, has_open_position):
        return None


class NoSignalStrategy:
    def fit(self, training_data):
        return FittedNoSignal()


def test_authenticated_backtest_uses_only_verified_persisted_ohlcv_and_replay_guard(tmp_path):
    ingestion, private_key, key_id = _persisted_ingestion()
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    key_store = SQLiteTrustedKeyStore(tmp_path / "trusted-keys.sqlite3")
    key_store.add_key(
        key_id,
        private_key.public_key(),
        created_at=START - timedelta(seconds=1),
    )
    replay_store = SQLiteReplayProtectionStore(tmp_path / "replay.sqlite3")
    service = AuthenticatedBacktestService(
        trusted_key_store=key_store,
        replay_protection_store=replay_store,
    )

    try:
        with Session(engine) as session:
            HistoricalDatasetPersistenceService().persist(
                session,
                ingestion,
                trusted_public_keys={key_id: private_key.public_key()},
            )
            run = service.run_persisted(
                session,
                ingestion.manifest.ingestion_id,
                NoSignalStrategy,
                train_bars=10,
                validation_bars=5,
                step_bars=5,
                starting_cash=Decimal("1000"),
                costs=CostModel(
                    fee_bps_per_side=Decimal("0"),
                    spread_bps=Decimal("0"),
                    slippage_bps=Decimal("0"),
                ),
                periods_per_year=525600,
                minimum_windows=3,
                minimum_observations=2,
                minimum_closed_trades=1,
                minimum_ratio_observations=2,
                minimum_ratio_trades=1,
            )

            assert run.evaluation.window_count >= 3
            assert run.evaluation.sample_status == "OK"
            assert all(not window.result.fills for window in run.windows)

            with pytest.raises(BacktestError, match="anti-replay"):
                service.run_persisted(
                    session,
                    ingestion.manifest.ingestion_id,
                    NoSignalStrategy,
                    train_bars=10,
                    validation_bars=5,
                    step_bars=5,
                    starting_cash=Decimal("1000"),
                    costs=CostModel(
                        fee_bps_per_side=Decimal("0"),
                        spread_bps=Decimal("0"),
                        slippage_bps=Decimal("0"),
                    ),
                    periods_per_year=525600,
                    minimum_windows=3,
                    minimum_observations=2,
                    minimum_closed_trades=1,
                    minimum_ratio_observations=2,
                    minimum_ratio_trades=1,
                )
    finally:
        engine.dispose()
