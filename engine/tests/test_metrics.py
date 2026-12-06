from dataclasses import replace
from decimal import Decimal

import pytest

from trading_engine.backtest import (
    BacktestError,
    MarketSignal,
    SignalAction,
    SimulationLedger,
    execute_signal_at_next_open,
)
from trading_engine.metrics import MetricsError, calculate_performance_metrics

from test_backtest import COSTS, bar, dataset


def closed_trade_result():
    bars = [
        bar(0),
        bar(1),
        replace(bar(2), open=Decimal("110"), high=Decimal("115")),
        bar(3),
        replace(bar(4), open=Decimal("90"), high=Decimal("105"), low=Decimal("85")),
    ]
    data = dataset(*bars)
    ledger = SimulationLedger(Decimal("1000"))
    fills = []

    enter = MarketSignal(SignalAction.ENTER_LONG, bars[0].close_time, Decimal("1"))
    buy, ledger = execute_signal_at_next_open(enter, bars[0], bars[1], COSTS, ledger)
    fills.append(buy)
    exit_signal = MarketSignal(SignalAction.EXIT_LONG, bars[1].close_time)
    sell, ledger = execute_signal_at_next_open(exit_signal, bars[1], bars[2], COSTS, ledger)
    fills.append(sell)

    enter_again = MarketSignal(SignalAction.ENTER_LONG, bars[2].close_time, Decimal("1"))
    buy_again, ledger = execute_signal_at_next_open(
        enter_again, bars[2], bars[3], COSTS, ledger
    )
    fills.append(buy_again)
    exit_again = MarketSignal(SignalAction.EXIT_LONG, bars[3].close_time)
    sell_again, _ = execute_signal_at_next_open(
        exit_again, bars[3], bars[4], COSTS, ledger
    )
    fills.append(sell_again)

    from trading_engine.results import build_backtest_result
    return build_backtest_result(
        data, fills, starting_cash=Decimal("1000"), costs=COSTS
    )


def test_metrics_report_closed_trade_statistics_net_of_both_fees():
    result = closed_trade_result()
    metrics = calculate_performance_metrics(
        result,
        periods_per_year=525600,
        minimum_observations=2,
        minimum_ratio_observations=2,
    )
    assert metrics.closed_trades == 2
    assert metrics.winning_trades == 1
    assert metrics.losing_trades == 1
    assert metrics.win_rate == Decimal("0.5")
    assert metrics.profit_factor is not None
    assert metrics.profit_factor > 0
    assert metrics.profit_factor_status == "OK"
    assert metrics.average_win is not None and metrics.average_win > 0
    assert metrics.average_loss is not None and metrics.average_loss > 0
    assert metrics.payoff_ratio is not None
    assert metrics.max_drawdown == result.max_drawdown


def test_metrics_mark_ratios_unavailable_for_insufficient_observations():
    result = closed_trade_result()
    metrics = calculate_performance_metrics(result, periods_per_year=365)
    assert metrics.observation_count == 5
    assert metrics.sharpe_ratio is None
    assert metrics.sharpe_status == "INSUFFICIENT_OBSERVATIONS"
    assert metrics.sortino_ratio is None
    assert metrics.sortino_status == "INSUFFICIENT_OBSERVATIONS"


def test_flat_equity_has_zero_volatility_and_no_downside_not_zero_ratios():
    from trading_engine.results import build_backtest_result
    data = dataset(bar(0), bar(1), bar(2))
    result = build_backtest_result(
        data, [], starting_cash=Decimal("1000"), costs=COSTS
    )
    metrics = calculate_performance_metrics(
        result, periods_per_year=365, minimum_observations=2
    )
    assert metrics.sharpe_ratio is None
    assert metrics.sharpe_status == "ZERO_VOLATILITY"
    assert metrics.sortino_ratio is None
    assert metrics.sortino_status == "NO_DOWNSIDE_DEVIATION"
    assert metrics.profit_factor is None
    assert metrics.profit_factor_status == "NO_LOSING_TRADES"
    assert metrics.win_rate is None


def test_open_position_is_not_counted_as_closed_trade():
    from trading_engine.results import build_backtest_result
    data = dataset(bar(0), bar(1), bar(2))
    signal = MarketSignal(SignalAction.ENTER_LONG, data.bars[0].close_time, Decimal("1"))
    fill, _ = execute_signal_at_next_open(signal, data.bars[0], data.bars[1], COSTS, SimulationLedger(Decimal("1000")))
    result = build_backtest_result(
        data, [fill], starting_cash=Decimal("1000"), costs=COSTS
    )
    metrics = calculate_performance_metrics(
        result, periods_per_year=365, minimum_observations=2
    )
    assert metrics.closed_trades == 0
    assert metrics.win_rate is None
    assert metrics.profit_factor_status == "NO_LOSING_TRADES"


@pytest.mark.parametrize("kwargs", [
    {"periods_per_year": 0},
    {"periods_per_year": 365, "minimum_observations": 0},
    {"periods_per_year": 365, "risk_free_rate_per_period": Decimal("NaN")},
])
def test_metrics_reject_invalid_conventions(kwargs):
    result = closed_trade_result()
    with pytest.raises(MetricsError):
        calculate_performance_metrics(result, **kwargs)


def test_profit_factor_is_undefined_when_there_are_only_winning_trades():
    from trading_engine.results import build_backtest_result

    first, second, third = bar(0), bar(1), replace(
        bar(2), open=Decimal("110"), high=Decimal("115")
    )
    data = dataset(first, second, third)
    signal = MarketSignal(SignalAction.ENTER_LONG, first.close_time, Decimal("1"))
    buy, ledger = execute_signal_at_next_open(
        signal, first, second, COSTS, SimulationLedger(Decimal("1000"))
    )
    exit_signal = MarketSignal(SignalAction.EXIT_LONG, second.close_time)
    sell, _ = execute_signal_at_next_open(exit_signal, second, third, COSTS, ledger)
    result = build_backtest_result(
        data, [buy, sell], starting_cash=Decimal("1000"), costs=COSTS
    )
    metrics = calculate_performance_metrics(
        result, periods_per_year=365, minimum_observations=2
    )
    assert metrics.closed_trades == 1
    assert metrics.winning_trades == 1
    assert metrics.profit_factor is None
    assert metrics.profit_factor_status == "NO_LOSING_TRADES"
    assert metrics.win_rate == Decimal("1")
    assert metrics.average_loss is None
    assert metrics.payoff_ratio is None
