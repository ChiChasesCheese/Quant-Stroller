from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics


def _equity(n: int = 504, mu: float = 0.0004, sigma: float = 0.01, seed: int = 0) -> pd.Series:
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.Series(np.cumprod(1 + rng.normal(mu, sigma, n)), index=idx)


def test_risk_free_default_zero_is_backward_compatible() -> None:
    eq = _equity()
    a = compute_metrics(eq)
    b = compute_metrics(eq, risk_free=0.0)
    assert a.sharpe == b.sharpe and a.sortino == b.sortino  # default unchanged


def test_risk_free_lowers_sharpe_and_sortino() -> None:
    eq = _equity()  # positive-drift series
    base = compute_metrics(eq)
    rf = compute_metrics(eq, risk_free=0.04)  # subtract a 4%/yr risk-free
    assert rf.sharpe < base.sharpe  # excess-return Sharpe is lower
    assert rf.sortino < base.sortino


def test_risk_free_leaves_absolute_metrics_untouched() -> None:
    eq = _equity()
    base = compute_metrics(eq)
    rf = compute_metrics(eq, risk_free=0.04)
    # CAGR / total return / drawdown are absolute — risk-free only affects the ratios
    assert rf.cagr == base.cagr
    assert rf.total_return == base.total_return
    assert rf.max_drawdown == base.max_drawdown


def test_risk_free_exact_shift() -> None:
    eq = _equity()
    base = compute_metrics(eq)
    rf_rate = 0.05
    rf = compute_metrics(eq, risk_free=rf_rate)
    # subtracting a constant per-period rate shifts the numerator only (std unchanged):
    # sharpe_rf = sharpe_0 - (rf/ppy)/std * sqrt(ppy)
    returns = eq.pct_change().dropna()
    expected = base.sharpe - (rf_rate / 252) / returns.std() * np.sqrt(252)
    assert rf.sharpe == __import__("pytest").approx(expected)
