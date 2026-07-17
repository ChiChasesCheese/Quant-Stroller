from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.benchmark import (
    alpha,
    beta,
    information_ratio,
    market_change,
    relative_summary,
)


def _bench(n: int = 252, seed: int = 0) -> pd.Series:
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.Series(rng.normal(0.0005, 0.01, n), index=idx)


def test_beta_two_when_returns_doubled() -> None:
    b = _bench()
    r = 2.0 * b  # Cov(2b, b)/Var(b) == 2
    assert np.isclose(beta(r, b), 2.0)


def test_beta_one_when_returns_equal_benchmark() -> None:
    b = _bench()
    assert np.isclose(beta(b, b), 1.0)


def test_beta_zero_variance_benchmark_is_nan() -> None:
    idx = pd.date_range("2020-01-01", periods=10, freq="B", tz="UTC")
    flat = pd.Series(0.01, index=idx)  # Var(b) == 0
    r = _bench(n=10)
    assert np.isnan(beta(r, flat))  # no div-by-zero crash


def test_alpha_zero_when_returns_equal_benchmark() -> None:
    b = _bench()
    assert abs(alpha(b, b)) < 1e-9  # beta==1, mean(r)-beta*mean(b)==0


def test_alpha_equals_const_times_periods() -> None:
    b = _bench()
    const = 0.001
    r = b + const  # beta stays 1; alpha == const annualized
    assert np.isclose(alpha(r, b, periods_per_year=252), const * 252)


def test_information_ratio_matches_active_series() -> None:
    b = _bench(seed=1)
    active = _bench(seed=2)  # known active = r - b
    r = b + active
    expected = active.mean() / active.std() * np.sqrt(252)
    assert np.isclose(information_ratio(r, b, periods_per_year=252), expected)


def test_information_ratio_zero_active_variance_is_nan() -> None:
    b = _bench()
    r = b + 0.01  # active is constant -> std 0
    assert np.isnan(information_ratio(r, b))


def test_market_change_hand_checkable() -> None:
    idx = pd.date_range("2020-01-01", periods=2, freq="B", tz="UTC")
    b = pd.Series([0.1, 0.1], index=idx)  # 1.1 * 1.1 - 1 == 0.21
    assert np.isclose(market_change(b), 0.21)


def test_relative_summary_bundles_all_fields() -> None:
    b = _bench()
    r = 1.5 * b + 0.0002
    summary = relative_summary(r, b)
    assert set(summary) == {
        "beta",
        "alpha",
        "information_ratio",
        "market_change",
        "total_return",
    }
    assert np.isclose(summary["beta"], 1.5)
    assert np.isclose(summary["market_change"], (1.0 + b).prod() - 1.0)
    assert np.isclose(summary["total_return"], (1.0 + r).prod() - 1.0)
    assert all(isinstance(v, float) for v in summary.values())


def test_indices_inner_join_and_dropna() -> None:
    idx = pd.date_range("2020-01-01", periods=6, freq="B", tz="UTC")
    r = pd.Series([0.01, 0.02, np.nan, 0.0, 0.01, 0.02], index=idx)
    # benchmark shifted by one day -> only the overlap (and non-NaN rows) is used
    b = pd.Series([0.01, 0.02, 0.0, 0.0, 0.01], index=idx[1:])
    out = relative_summary(r, b)
    assert np.isfinite(out["beta"])  # aligned without raising on misaligned/NaN
