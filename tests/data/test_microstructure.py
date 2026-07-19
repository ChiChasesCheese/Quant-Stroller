"""Hermetic tests for microstructure indicators (Roll 1984 effective spread).

Zero network, synthetic data only — mirrors tests/data/test_liquidity.py style.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.liquidity import roll_spread


def _series(vals: np.ndarray | list[float]) -> pd.Series:
    idx = pd.date_range("2020-01-01", periods=len(vals), freq="B", tz="UTC")
    return pd.Series(vals, index=idx, dtype=float)


def _bounce_series(n: int, spread: float, seed: int) -> pd.Series:
    """Constant efficient price m, observed p_t = m + (spread/2) * q_t, q_t iid ±1.

    Under Roll (1984) this gives Cov(dp_t, dp_{t-1}) = -spread^2/4 exactly in
    expectation, so the estimator should recover `spread`."""
    rng = np.random.default_rng(seed)
    sides = rng.choice([-1.0, 1.0], size=n)
    return _series(100.0 + (spread / 2.0) * sides)


def test_roll_recovers_known_spread() -> None:
    """Seeded bid-ask bounce with s=0.02 → estimate within Monte-Carlo tolerance.

    Tolerance: with window=1000 covariance pairs, SE(cov-hat) ≈ var(dp)/sqrt(1000)
    = (s^2/2)/31.6 ≈ 6.3e-6, and dS/dcov = 1/sqrt(-cov) = 2/s = 100, so
    SE(S-hat) ≈ 6.3e-4. 0.003 is ~5 SE — safe for a fixed seed."""
    s = 0.02
    prices = _bounce_series(1200, spread=s, seed=7)
    est = roll_spread(prices, window=1000)
    assert abs(float(est.iloc[-1]) - s) < 0.003


def test_roll_positive_serial_covariance_is_zero() -> None:
    """Trending series (dp strictly increasing → positive serial covariance)
    must yield 0.0 — not NaN, not a complex/negative-sqrt artifact."""
    t = np.arange(60, dtype=float)
    prices = _series(100.0 + t**2)  # dp = 2t-1, strictly increasing → cov > 0
    est = roll_spread(prices, window=20)
    tail = est.iloc[25:]
    assert (tail == 0.0).all()
    assert not tail.isna().any()


def test_roll_no_lookahead_truncation_invariance() -> None:
    """Value at t is unchanged when all future data (t+1...) is removed."""
    prices = _bounce_series(300, spread=0.05, seed=11)
    full = roll_spread(prices, window=50)
    k = 200
    truncated = roll_spread(prices.iloc[: k + 1], window=50)
    assert float(full.iloc[k]) == float(truncated.iloc[k])


def test_roll_nan_until_window_fills() -> None:
    """Indexed like input; NaN while the trailing window is unfilled (diff + lag
    consume two observations before the first covariance pair exists)."""
    prices = _bounce_series(40, spread=0.02, seed=3)
    window = 10
    est = roll_spread(prices, window=window)
    assert est.index.equals(prices.index)
    # first valid dp pair is at position 2; a full window of pairs ends at 2+window-1
    assert est.iloc[: window + 1].isna().all()
    assert est.iloc[window + 1 :].notna().all()
