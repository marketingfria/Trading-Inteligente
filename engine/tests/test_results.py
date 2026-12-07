from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from trading_engine.backtest import (
    BacktestError,
    MarketSignal,
    SignalAction,
    SimulationLedger,
    execute_signal_at_next_open,
)
from trading_engine.results import build_backtest_result

from test_backtest import COSTS, START, bar, dataset


def make_buy_fills(data):
    first, second = data.bars[:2]
    signal = MarketSignal(SignalAction.ENTER_LONG, first.close_time, Decimal("2"))
    fill, _ = execute_signal_at_next_open(
        signal, first, second, COSTS, SimulationLedger(Decimal("1000"))
    )
    return [fill]


def test_equity_curve_marks_at_each_close_and_reconciles_ledger():
    data = dataset(bar(0), bar(1), bar(2))
    result = build_backtest_result(
        data, make_buy_fills(data), starting_cash=Decimal("1000"), costs=COSTS
    )
    assert len(result.equity_curve) == 3
    assert result.equity_curve[0].equity == Decimal("1000")
    assert result.equity_curve[1].cash == Decimal("799.6999000")
    assert result.equity_curve[1].position_quantity == Decimal("2")
    assert result.equity_curve[1].unrealized_pnl == Decimal("3.6999000")
    assert result.final_equity == result.equity_curve[-1].equity
    assert result.final_ledger.cash + result.final_ledger.quantity * Decimal("102") == result.final_equity
    assert result.manifest.dataset_sha256 == data.manifest.content_sha256


def test_result_manifest_is_reproducible_and_sensitive_to_costs():
    data = dataset(bar(0), bar(1), bar(2))
    fills = make_buy_fills(data)
    one = build_backtest_result(data, fills, starting_cash=Decimal("1000"), costs=COSTS)
    two = build_backtest_result(data, fills, starting_cash=Decimal("1000"), costs=COSTS)
    assert one.manifest.result_sha256 == two.manifest.result_sha256
    changed_costs = replace(COSTS, fee_bps_per_side=Decimal("11"))
    with pytest.raises(BacktestError, match="comisión"):
        build_backtest_result(data, fills, starting_cash=Decimal("1000"), costs=changed_costs)


def test_rejects_duplicate_or_out_of_dataset_fills():
    data = dataset(bar(0), bar(1), bar(2))
    fill = make_buy_fills(data)[0]
    with pytest.raises(BacktestError, match="duplicados"):
        build_backtest_result(data, [fill, fill], starting_cash=Decimal("1000"), costs=COSTS)
    misplaced = replace(fill, execution_time=bar(9).open_time)
    with pytest.raises(BacktestError, match="no coincide"):
        build_backtest_result(data, [misplaced], starting_cash=Decimal("1000"), costs=COSTS)


def test_rejects_fills_with_wrong_symbol_or_execution_before_signal():
    data = dataset(bar(0), bar(1), bar(2))
    fill = make_buy_fills(data)[0]
    wrong_symbol = replace(fill, symbol="ETHUSDT")
    with pytest.raises(BacktestError, match="otro símbolo"):
        build_backtest_result(data, [wrong_symbol], starting_cash=Decimal("1000"), costs=COSTS)
    invalid_time = replace(fill, signal_time=fill.execution_time)
    with pytest.raises(BacktestError, match="barra inmediatamente anterior"):
        build_backtest_result(data, [invalid_time], starting_cash=Decimal("1000"), costs=COSTS)


def test_rejects_fill_price_or_signal_not_supported_by_dataset():
    data = dataset(bar(0), bar(1), bar(2))
    fill = make_buy_fills(data)[0]
    wrong_price = replace(fill, price=fill.price + Decimal("0.01"))
    wrong_notional = replace(wrong_price, notional=wrong_price.quantity * wrong_price.price)
    with pytest.raises(BacktestError, match="spread y slippage"):
        build_backtest_result(data, [wrong_notional], starting_cash=Decimal("1000"), costs=COSTS)
    wrong_signal = replace(fill, signal_time=fill.signal_time - __import__("datetime").timedelta(minutes=1))
    with pytest.raises(BacktestError, match="barra inmediatamente anterior"):
        build_backtest_result(data, [wrong_signal], starting_cash=Decimal("1000"), costs=COSTS)


def test_rejects_fill_after_gap_in_dataset():
    from dataclasses import replace
    from trading_engine.ohlcv import validate_ohlcv_dataset

    contiguous = dataset(bar(0), bar(1))
    fill = make_buy_fills(contiguous)[0]
    gap_data = validate_ohlcv_dataset(
        [bar(0), bar(2)],
        requested_start=START,
        requested_end=START + __import__("datetime").timedelta(minutes=10),
        captured_at=START + timedelta(days=1),
        allow_gaps=True,
    )
    crossed_gap_fill = replace(fill, execution_time=bar(2).open_time)

    with pytest.raises(BacktestError, match="después de un hueco"):
        build_backtest_result(
            gap_data,
            [crossed_gap_fill],
            starting_cash=Decimal("1000"),
            costs=COSTS,
        )


def test_reconciles_closed_position_realized_pnl_and_drawdown():
    from dataclasses import replace
    from trading_engine.backtest import SignalAction, MarketSignal, execute_signal_at_next_open

    first, second, third = bar(0), bar(1), replace(bar(2), close=Decimal("95"))
    data = dataset(first, second, third)
    buy_signal = MarketSignal(SignalAction.ENTER_LONG, first.close_time, Decimal("2"))
    buy, ledger = execute_signal_at_next_open(
        buy_signal, first, second, COSTS, SimulationLedger(Decimal("1000"))
    )
    sell_signal = MarketSignal(SignalAction.EXIT_LONG, second.close_time)
    sell, _ = execute_signal_at_next_open(sell_signal, second, third, COSTS, ledger)

    result = build_backtest_result(
        data, [buy, sell], starting_cash=Decimal("1000"), costs=COSTS
    )
    assert result.final_ledger.quantity == 0
    assert result.final_ledger.average_entry_cost == 0
    assert result.equity_curve[-1].unrealized_pnl == 0
    assert result.equity_curve[-1].realized_pnl == (
        sell.notional - sell.fee - buy.notional - buy.fee
    )
    assert result.final_equity == result.final_ledger.cash
    assert result.max_drawdown > 0
