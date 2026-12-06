from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from trading_engine.backtest import (
    BacktestError,
    CostModel,
    FillSide,
    MarketSignal,
    SignalAction,
    SimulationLedger,
    execute_signal_at_next_open,
    iter_causal_pairs,
)
from trading_engine.ohlcv import OHLCVBar, validate_ohlcv_dataset


UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)
CAPTURED = START + timedelta(days=1)
COSTS = CostModel(
    fee_bps_per_side=Decimal("10"),
    spread_bps=Decimal("4"),
    slippage_bps=Decimal("3"),
)


def bar(offset=0):
    return OHLCVBar(
        symbol="BTCUSDT",
        interval="1m",
        open_time=START + timedelta(minutes=offset),
        close_time=START + timedelta(minutes=offset, seconds=59, milliseconds=999),
        open=Decimal("100"),
        high=Decimal("105"),
        low=Decimal("95"),
        close=Decimal("102"),
        volume=Decimal("1.25"),
        source="fixture-v1",
        ingested_at=CAPTURED,
    )


def dataset(*bars):
    return validate_ohlcv_dataset(
        bars,
        requested_start=START,
        requested_end=START + timedelta(minutes=10),
        captured_at=CAPTURED,
    )


def test_causal_iterator_pairs_only_next_bar():
    pairs = list(iter_causal_pairs(dataset(bar(0), bar(1), bar(2))))
    assert len(pairs) == 2
    assert pairs[0] == (bar(0), bar(1))
    assert pairs[0][1].open_time > pairs[0][0].close_time


def test_market_buy_fills_at_next_open_with_adverse_costs_and_stable_id():
    signal_bar, next_bar = next(iter(iter_causal_pairs(dataset(bar(0), bar(1)))))
    signal = MarketSignal(SignalAction.ENTER_LONG, signal_bar.close_time, Decimal("2"))
    ledger = SimulationLedger(Decimal("1000"))
    fill, updated = execute_signal_at_next_open(signal, signal_bar, next_bar, COSTS, ledger)

    # 2 bps half-spread + 3 bps slippage => 0.05% adverse buy price.
    assert fill.side is FillSide.BUY
    assert fill.reference_price == Decimal("100")
    assert fill.price == Decimal("100.0500")
    assert fill.execution_time == next_bar.open_time
    assert fill.fee == Decimal("0.2001000")
    assert updated.quantity == Decimal("2")
    assert updated.cash == Decimal("799.6999000")
    repeat, _ = execute_signal_at_next_open(signal, signal_bar, next_bar, COSTS, ledger)
    assert repeat.fill_id == fill.fill_id


def test_sell_closes_position_and_realized_pnl_includes_both_fees():
    signal_bar, next_bar, final_bar = (bar(0), bar(1), bar(2))
    ledger = SimulationLedger(Decimal("1000"))
    buy_signal = MarketSignal(SignalAction.ENTER_LONG, signal_bar.close_time, Decimal("2"))
    buy, ledger = execute_signal_at_next_open(buy_signal, signal_bar, next_bar, COSTS, ledger)

    sell_signal = MarketSignal(SignalAction.EXIT_LONG, next_bar.close_time)
    sell, closed = execute_signal_at_next_open(sell_signal, next_bar, final_bar, COSTS, ledger)
    assert sell.side is FillSide.SELL
    assert sell.price == Decimal("99.9500")
    assert closed.quantity == 0
    assert closed.average_entry_cost == 0
    assert closed.fees_paid == buy.fee + sell.fee
    assert closed.realized_pnl == (sell.notional - sell.fee) - (buy.notional + buy.fee)


def test_rejects_same_bar_lookahead_and_signal_not_at_close():
    first, second = next(iter(iter_causal_pairs(dataset(bar(0), bar(1)))))
    ledger = SimulationLedger(Decimal("1000"))
    signal = MarketSignal(SignalAction.ENTER_LONG, first.close_time, Decimal("1"))
    with pytest.raises(BacktestError, match="posterior"):
        execute_signal_at_next_open(signal, first, first, COSTS, ledger)
    wrong_time = MarketSignal(SignalAction.ENTER_LONG, first.open_time, Decimal("1"))
    with pytest.raises(BacktestError, match="cierre"):
        execute_signal_at_next_open(wrong_time, first, second, COSTS, ledger)


def test_ledger_rejects_overspend_and_second_open_position():
    first, second, third = bar(0), bar(1), bar(2)
    ledger = SimulationLedger(Decimal("10"))
    too_large = MarketSignal(SignalAction.ENTER_LONG, first.close_time, Decimal("1"))
    with pytest.raises(BacktestError, match="insuficiente"):
        execute_signal_at_next_open(too_large, first, second, COSTS, ledger)

    funded = SimulationLedger(Decimal("1000"))
    buy_signal = MarketSignal(SignalAction.ENTER_LONG, first.close_time, Decimal("1"))
    _, funded = execute_signal_at_next_open(buy_signal, first, second, COSTS, funded)
    second_buy = MarketSignal(SignalAction.ENTER_LONG, second.close_time, Decimal("1"))
    with pytest.raises(BacktestError, match="Ya existe"):
        execute_signal_at_next_open(second_buy, second, third, COSTS, funded)


def test_rejects_negative_costs_and_invalid_equity_mark():
    with pytest.raises(BacktestError):
        CostModel(Decimal("-1"), Decimal("0"), Decimal("0"))
    with pytest.raises(BacktestError):
        SimulationLedger(Decimal("100")).equity(Decimal("0"))
