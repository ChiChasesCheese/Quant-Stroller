from __future__ import annotations

import pandas as pd
import pytest

from quant.backtest.trades import trade_stats, trades_from_weights


def _frame(rows: dict[str, list[float]], start: str = "2020-01-01") -> pd.DataFrame:
    n = len(next(iter(rows.values())))
    idx = pd.date_range(start, periods=n, freq="B", tz="UTC")
    return pd.DataFrame(rows, index=idx)


def test_single_long_segment_is_one_trade_with_summed_pnl() -> None:
    # Weight is the position HELD on day t; return is that day's return of the
    # position. A trade = a maximal run of consecutive non-zero, same-signed days.
    weights = _frame({"A": [0.0, 0.5, 0.5, 0.0]})
    returns = _frame({"A": [0.10, 0.02, -0.01, 0.20]})

    trades = trades_from_weights(weights, returns)

    assert len(trades) == 1
    t = trades.iloc[0]
    assert t["ticker"] == "A"
    assert t["direction"] == 1
    # entry on the first held day, exit on the last held day
    assert t["entry_date"] == weights.index[1]
    assert t["exit_date"] == weights.index[2]
    assert t["bars"] == 2
    # pnl = sum_t weight_t * return_t over the segment (days 1 and 2 only)
    assert t["pnl"] == pytest.approx(0.5 * 0.02 + 0.5 * -0.01)


def test_sign_flip_without_zero_splits_into_two_trades() -> None:
    # +,+, then -,- with no zero between => a long trade then a short trade.
    weights = _frame({"A": [0.5, 0.5, -0.5, -0.5]})
    returns = _frame({"A": [0.01, 0.02, 0.03, 0.04]})

    trades = trades_from_weights(weights, returns)

    assert list(trades["direction"]) == [1, -1]
    long_t, short_t = trades.iloc[0], trades.iloc[1]
    assert long_t["bars"] == 2 and short_t["bars"] == 2
    assert long_t["entry_date"] == weights.index[0]
    assert long_t["exit_date"] == weights.index[1]
    assert short_t["entry_date"] == weights.index[2]
    assert short_t["exit_date"] == weights.index[3]
    assert long_t["pnl"] == pytest.approx(0.5 * 0.01 + 0.5 * 0.02)
    assert short_t["pnl"] == pytest.approx(-0.5 * 0.03 + -0.5 * 0.04)


def test_zero_gap_splits_same_signed_runs_and_multiple_tickers() -> None:
    weights = _frame({"A": [0.5, 0.0, 0.5, 0.5], "B": [0.0, -0.2, -0.2, 0.0]})
    returns = _frame({"A": [0.01, 0.01, 0.02, 0.03], "B": [0.05, 0.01, 0.02, 0.05]})

    trades = trades_from_weights(weights, returns)

    a = trades[trades["ticker"] == "A"].reset_index(drop=True)
    b = trades[trades["ticker"] == "B"].reset_index(drop=True)
    assert list(a["bars"]) == [1, 2]  # day0 alone, then days 2-3
    assert list(b["direction"]) == [-1]
    assert b.iloc[0]["bars"] == 2  # days 1-2 only (day3 weight is zero)


def _trades(pnls: list[float], bars: list[int] | None = None) -> pd.DataFrame:
    bars = bars or [1] * len(pnls)
    return pd.DataFrame(
        {
            "ticker": ["X"] * len(pnls),
            "entry_date": pd.NaT,
            "exit_date": pd.NaT,
            "direction": [1] * len(pnls),
            "pnl": pnls,
            "bars": bars,
        }
    )


def test_trade_stats_basic_aggregates() -> None:
    trades = _trades([0.10, -0.04, 0.06, -0.02], bars=[3, 1, 5, 2])
    s = trade_stats(trades)

    assert s["n_trades"] == 4
    assert s["win_rate"] == pytest.approx(0.5)
    assert s["profit_factor"] == pytest.approx((0.10 + 0.06) / (0.04 + 0.02))
    assert s["expectancy"] == pytest.approx((0.10 - 0.04 + 0.06 - 0.02) / 4)
    assert s["avg_bars"] == pytest.approx((3 + 1 + 5 + 2) / 4)
    assert s["best"] == pytest.approx(0.10)
    assert s["worst"] == pytest.approx(-0.04)


def test_trade_stats_zero_losses_profit_factor_is_inf() -> None:
    s = trade_stats(_trades([0.05, 0.02]))
    assert s["profit_factor"] == float("inf")  # no losses => undefined; sentinel = +inf
    assert s["win_rate"] == pytest.approx(1.0)


def test_trade_stats_empty_is_safe() -> None:
    s = trade_stats(trades_from_weights(_frame({"A": [0.0, 0.0]}), _frame({"A": [0.0, 0.0]})))
    assert s["n_trades"] == 0
    assert s["win_rate"] == 0.0
    assert s["profit_factor"] == 0.0  # no trades => 0, not inf
    assert s["expectancy"] == 0.0
    assert s["avg_bars"] == 0.0
    assert s["best"] == 0.0
    assert s["worst"] == 0.0


def test_compute_metrics_keeps_existing_fields() -> None:
    from quant.backtest.metrics import compute_metrics

    eq = pd.Series([100.0, 101.0, 102.0, 103.0])
    res = compute_metrics(eq)
    # existing summary keys must remain present and behave unchanged
    summary = res.summary()
    for k in ("total_return", "cagr", "sharpe", "sortino", "max_drawdown", "calmar"):
        assert k in summary
    assert summary["total_return"] == pytest.approx(0.03)


def test_compute_metrics_adds_equity_curve_metrics() -> None:
    from quant.backtest.metrics import compute_metrics

    # returns:        +1%   -1%   +0.5%   +2%   (peak at idx0, underwater 1-2, recover idx3)
    eq = pd.Series([100.0, 101.0, 99.99, 100.49, 102.5])
    res = compute_metrics(eq)
    rets = eq.pct_change().dropna()

    assert res.best_day == pytest.approx(rets.max())
    assert res.worst_day == pytest.approx(rets.min())
    assert res.avg_daily_return == pytest.approx(rets.mean())
    assert res.win_day_pct == pytest.approx((rets > 0).mean())
    # longest consecutive run of bars below a prior peak: idx1 (101) then idx2,3
    # are below 101 until idx4 recovers -> 2 bars underwater
    assert res.max_drawdown_duration == 2


def test_max_drawdown_duration_counts_trailing_underwater() -> None:
    from quant.backtest.metrics import compute_metrics

    # never recovers: peak at idx0, underwater for the rest (3 bars)
    eq = pd.Series([100.0, 99.0, 98.0, 97.0])
    res = compute_metrics(eq)
    assert res.max_drawdown_duration == 3


def test_compute_metrics_empty_equity_has_zero_new_metrics() -> None:
    from quant.backtest.metrics import compute_metrics

    res = compute_metrics(pd.Series(dtype=float))
    assert res.max_drawdown_duration == 0
    assert res.best_day == 0.0
    assert res.worst_day == 0.0
    assert res.avg_daily_return == 0.0
    assert res.win_day_pct == 0.0
