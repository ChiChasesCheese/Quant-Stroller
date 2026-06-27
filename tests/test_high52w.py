"""Unit tests for High52WRatio factor + High52WMomentum strategy.

Test contract (per CLAUDE.md / routine.md):
  - construction / arg validation
  - shape / dtype / UTC discipline on real-ish panels
  - NaN-heavy (not-yet-listed) inputs do not crash and stay flat
  - causality: signal at bar t is invariant to data after t (truncation test)
  - against a hand-constructed path, the ratio matches its definition
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.high52w import High52WRatio
from quant.strategy.high52w import High52WMomentum


def _bars(close: np.ndarray, high: np.ndarray | None = None) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2010-01-01", periods=n, freq="D", tz="UTC")
    c = pd.Series(close.astype(float), index=idx)
    h = pd.Series((high if high is not None else close).astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": c, "high": h, "low": c, "close": c, "volume": 1.0}
    ).reset_index(drop=True)


def _panel(n: int = 400, m: int = 6, seed: int = 0) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2010-01-01", periods=n, freq="D", tz="UTC")
    close = pd.DataFrame(
        {f"A{j}": 100 + np.cumsum(rng.normal(0, 1, n)) for j in range(m)}, index=idx
    )
    high = close + np.abs(rng.normal(0, 0.5, (n, m)))
    return close, high


# ------------------------------- Factor --------------------------------------


def test_factor_rejects_bad_window() -> None:
    with pytest.raises(ValueError):
        High52WRatio(window=1)


def test_factor_name_and_dtype() -> None:
    f = High52WRatio(window=20)
    s = f(_bars(np.linspace(100, 200, 60)))
    assert s.name == "high52w_ratio_20"
    assert s.dtype == float
    assert len(s) == 60


def test_factor_monotonic_rise_is_at_high() -> None:
    """A strictly rising close==high sits exactly at its trailing high → ratio 1.0."""
    close = np.linspace(100, 200, 60)
    s = High52WRatio(window=20)(_bars(close, high=close))
    # After the window warm-up, every bar is its own trailing high.
    assert s.iloc[19:].notna().all()
    np.testing.assert_allclose(s.iloc[19:].to_numpy(), 1.0, atol=1e-9)


def test_factor_ratio_in_unit_interval_and_below_high() -> None:
    close = np.r_[np.linspace(100, 200, 40), np.linspace(200, 150, 40)]
    s = High52WRatio(window=20)(_bars(close)).dropna()
    assert (s > 0).all() and (s <= 1.0 + 1e-9).all()
    # On the downleg, close < trailing high → ratio strictly < 1.
    assert s.iloc[-1] < 1.0


def test_factor_known_value() -> None:
    """Hand-checked: ratio[t] = close[t] / max(high[t-w+1..t])."""
    close = np.array([10, 11, 9, 8, 12, 7], dtype=float)
    high = np.array([10, 12, 9, 8, 13, 7], dtype=float)
    s = High52WRatio(window=3, min_periods=3)(_bars(close, high))
    # t=2: max(high[0..2]) = 12, close 9 -> 0.75
    assert s.iloc[2] == pytest.approx(9 / 12)
    # t=4: max(high[2..4]) = 13, close 12 -> 12/13
    assert s.iloc[4] == pytest.approx(12 / 13)


def test_factor_leading_nan_does_not_crash() -> None:
    close = np.r_[np.full(30, np.nan), 100 + np.cumsum(np.ones(70))]
    s = High52WRatio(window=20)(_bars(close))
    assert len(s) == 100
    assert s.iloc[:30].isna().all()  # no ratio while not "listed"


def test_factor_no_lookahead() -> None:
    rng = np.random.default_rng(7)
    close = 100 + np.cumsum(rng.normal(0, 1, 400))
    high = close + np.abs(rng.normal(0, 0.5, 400))
    full = High52WRatio(window=60)(_bars(close, high))
    short = High52WRatio(window=60)(_bars(close[:250], high[:250]))
    pd.testing.assert_series_equal(
        full.iloc[:250].reset_index(drop=True), short.reset_index(drop=True), check_names=False
    )


# ------------------------------ Strategy -------------------------------------


def test_strategy_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        High52WMomentum(window=1)
    with pytest.raises(ValueError):
        High52WMomentum(top_k=0)
    with pytest.raises(ValueError):
        High52WMomentum(holding_period=0)


def test_strategy_weights_shape_and_bounds() -> None:
    close, high = _panel()
    strat = High52WMomentum(window=120, top_k=2, holding_period=21, min_valid_history=120)
    w = strat.weights_from_high(high, close)
    assert w.shape == close.shape
    assert (w.index == close.index).all()
    assert list(w.columns) == list(close.columns)
    # long-only, each row sums to <= 1 + eps, never negative
    assert (w.values >= -1e-12).all()
    assert (w.sum(axis=1) <= 1.0 + 1e-9).all()
    # at most top_k names held
    assert int((w > 0).sum(axis=1).max()) <= 2


def test_strategy_flat_before_min_history() -> None:
    close, high = _panel(n=300)
    strat = High52WMomentum(window=120, top_k=2, holding_period=21, min_valid_history=200)
    w = strat.weights_from_high(high, close)
    # Nothing eligible before 200 valid bars → fully in cash.
    assert (w.iloc[:199].sum(axis=1) == 0).all()


def test_strategy_handles_leading_nan() -> None:
    close, high = _panel(n=400)
    close.iloc[:60, 0] = np.nan
    high.iloc[:60, 0] = np.nan
    strat = High52WMomentum(window=120, top_k=2, holding_period=21, min_valid_history=120)
    w = strat.weights_from_high(high, close)
    assert not w.isna().any().any()
    # The not-yet-listed name carries no weight during its NaN region.
    assert (w.iloc[:60, 0] == 0).all()


def test_strategy_close_and_high_ratio_close() -> None:
    """High-based and close-based ratios should agree closely for liquid-like data."""
    close, high = _panel()
    strat = High52WMomentum(window=120)
    rc = strat.ratio_from_close(close)
    rh = strat.ratio_from_high(high, close)
    both = pd.concat([rc.stack(), rh.stack()], axis=1).dropna()
    assert both.corr().iloc[0, 1] > 0.95


def test_strategy_no_lookahead() -> None:
    close, high = _panel(n=500, seed=3)
    strat = High52WMomentum(window=120, top_k=3, holding_period=21, min_valid_history=120)
    full = strat.weights_from_high(high, close)
    short = strat.weights_from_high(high.iloc[:300], close.iloc[:300])
    pd.testing.assert_frame_equal(
        full.iloc[:300].reset_index(drop=True), short.reset_index(drop=True)
    )


def test_strategy_runs_under_portfolio_engine() -> None:
    from quant.backtest.portfolio_engine import PortfolioEngine

    close, high = _panel(n=600)
    strat = High52WMomentum(window=120, top_k=2, holding_period=21, min_valid_history=120)
    w = strat.weights_from_high(high, close)
    res = PortfolioEngine(init_cash=100_000.0, fees_bps=5.0, periods_per_year=252).run(close, w)
    assert len(res.equity) == 600
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert np.isfinite(res.summary()[key])
