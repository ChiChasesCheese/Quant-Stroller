"""Tests-as-spec for book turnover + cost drag — the cost side of the capacity tradeoff.

A fast-decaying alpha must be re-traded often; turnover times the per-unit cost is the drag
that eats the edge (WorldQuant: returns scale with volatility, not turnover). `portfolio_turnover`
is the standard one-sided turnover (1.0 = replace the whole book once per period); `cost_drag`
turns the actually-traded notional into an annualized return drag.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.turnover import cost_drag, portfolio_turnover


def _alternating(n: int = 6) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=n, freq="B")
    rows = [[1.0, 0.0] if i % 2 == 0 else [0.0, 1.0] for i in range(n)]
    return pd.DataFrame(rows, index=idx, columns=["a", "b"])


def test_static_book_has_zero_turnover() -> None:
    idx = pd.date_range("2020-01-01", periods=5, freq="B")
    static = pd.DataFrame([[0.6, 0.4]] * 5, index=idx, columns=["a", "b"])
    assert portfolio_turnover(static) == 0.0


def test_full_flip_each_period_is_unit_turnover() -> None:
    # one-sided turnover: completely replacing the book each period = 1.0
    assert abs(portfolio_turnover(_alternating()) - 1.0) < 1e-12


def test_half_rebalance_is_half_turnover() -> None:
    idx = pd.date_range("2020-01-01", periods=2, freq="B")
    w = pd.DataFrame([[1.0, 0.0], [0.5, 0.5]], index=idx, columns=["a", "b"])
    # sold 0.5 of a, bought 0.5 of b -> one-sided turnover 0.5
    assert abs(portfolio_turnover(w) - 0.5) < 1e-12


def test_cost_drag_is_traded_notional_times_cost_annualized() -> None:
    # full flip: traded notional 2.0/period, 10bps one-way, 252 periods -> 2*0.001*252
    drag = cost_drag(_alternating(), cost_bps=10.0, periods_per_year=252)
    assert abs(drag - 2.0 * (10.0 / 1e4) * 252) < 1e-9


def test_cost_drag_is_twice_turnover_times_cost() -> None:
    w = _alternating()
    drag = cost_drag(w, cost_bps=7.5, periods_per_year=252)
    expected = 2.0 * portfolio_turnover(w) * (7.5 / 1e4) * 252
    assert abs(drag - expected) < 1e-9


def test_static_book_has_zero_cost_drag() -> None:
    idx = pd.date_range("2020-01-01", periods=5, freq="B")
    static = pd.DataFrame([[0.6, 0.4]] * 5, index=idx, columns=["a", "b"])
    assert cost_drag(static, cost_bps=10.0) == 0.0


def test_nans_are_treated_as_flat_positions() -> None:
    idx = pd.date_range("2020-01-01", periods=3, freq="B")
    w = pd.DataFrame(
        [[np.nan, 1.0], [1.0, np.nan], [np.nan, np.nan]], index=idx, columns=["a", "b"]
    )
    # NaN -> 0; row1: (1,0) vs (0,1) flip = 1.0; row2: (0,0) vs (1,0) = 0.5; mean = 0.75
    assert abs(portfolio_turnover(w) - 0.75) < 1e-12


def test_single_row_has_zero_turnover() -> None:
    idx = pd.date_range("2020-01-01", periods=1, freq="B")
    w = pd.DataFrame([[0.5, 0.5]], index=idx, columns=["a", "b"])
    assert portfolio_turnover(w) == 0.0
