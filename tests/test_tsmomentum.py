"""Unit tests for TSMomentum + TSMomSignal factor.

Test contract:
  - dtype/shape/UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: weights at bar t never depend on close[t+1]
  - against a hand-constructed price panel, weights fire where the
    sign-of-past-return + vol-scaling logic predicts they must.
  - vol scaling actually balances: a higher-vol asset gets a smaller weight
    than a lower-vol asset, given the same momentum signal.
  - long-only no-leverage: every row sums to ≤ 1.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.price_vol import TSMomSignal
from quant.strategy.tsmomentum import TSMomentum


def _trending_panel(
    n: int = 400,
    n_assets: int = 3,
    annual_drifts: list[float] | None = None,
    annual_vols: list[float] | None = None,
    seed: int = 0,
) -> pd.DataFrame:
    """Build a multi-asset close panel of geometric Brownian motion."""
    if annual_drifts is None:
        annual_drifts = [0.10, -0.05, 0.0][:n_assets]
    if annual_vols is None:
        annual_vols = [0.15, 0.30, 0.10][:n_assets]
    if len(annual_drifts) != n_assets or len(annual_vols) != n_assets:
        raise ValueError("drift / vol lists must match n_assets")

    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    daily_drifts = np.array(annual_drifts) / 252.0
    daily_vols = np.array(annual_vols) / np.sqrt(252.0)

    log_rets = rng.normal(loc=daily_drifts, scale=daily_vols, size=(n, n_assets))
    log_prices = np.cumsum(log_rets, axis=0) + np.log(100.0)
    close = pd.DataFrame(
        np.exp(log_prices),
        index=idx,
        columns=[f"A{i}" for i in range(n_assets)],
    )
    return close


# -----------------------------  Factor tests  ----------------------------


def test_tsmom_signal_basic_shape_and_name() -> None:
    f = TSMomSignal(lookback=20)
    idx = pd.date_range("2024-01-01", periods=40, freq="D", tz="UTC")
    close = pd.Series(100 + np.arange(40, dtype=float), index=idx)
    bars = pd.DataFrame(
        {"ts": idx, "open": close, "high": close, "low": close, "close": close, "volume": 0.0}
    ).reset_index(drop=True)
    sig = f(bars)
    assert len(sig) == 40
    assert sig.name == "tsmom_sign_20"
    # First ``lookback`` bars are NaN (pct_change(lookback) needs that history).
    assert sig.iloc[:20].isna().all()
    # After warm-up, uptrend → +1 everywhere.
    assert (sig.iloc[20:] == 1.0).all()


def test_tsmom_signal_downtrend_returns_minus_one() -> None:
    f = TSMomSignal(lookback=20)
    idx = pd.date_range("2024-01-01", periods=40, freq="D", tz="UTC")
    close = pd.Series(200 - np.arange(40, dtype=float), index=idx)
    bars = pd.DataFrame(
        {"ts": idx, "open": close, "high": close, "low": close, "close": close, "volume": 0.0}
    ).reset_index(drop=True)
    sig = f(bars)
    assert (sig.iloc[20:] == -1.0).all()


def test_tsmom_signal_rejects_bad_lookback() -> None:
    with pytest.raises(ValueError):
        TSMomSignal(lookback=1)


# ---------------------------  Strategy tests  ----------------------------


def test_tsmomentum_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TSMomentum(lookback=1)
    with pytest.raises(ValueError):
        TSMomentum(vol_window=2)
    with pytest.raises(ValueError):
        TSMomentum(target_vol=0)
    with pytest.raises(ValueError):
        TSMomentum(rebalance_days=0)
    with pytest.raises(ValueError):
        TSMomentum(skip=-1)
    with pytest.raises(ValueError):
        TSMomentum(periods_per_year=0)
    with pytest.raises(ValueError):
        TSMomentum(max_weight=0)
    with pytest.raises(ValueError):
        TSMomentum(max_weight=1.5)


def test_tsmomentum_weights_long_only_and_sum_le_one() -> None:
    """Across a noisy 3-asset panel, every row's weight sum is in [0, 1]."""
    close = _trending_panel(n=500, n_assets=3, seed=1)
    strat = TSMomentum(lookback=63, vol_window=30, target_vol=0.08, rebalance_days=5)
    w = strat.target_weights(close)
    assert w.shape == close.shape
    assert (w >= 0).all().all()
    # 1e-9 numerical slop for floating-point rounding through the
    # multiplicative normalization step.
    assert (w.sum(axis=1) <= 1.0 + 1e-9).all()


def test_tsmomentum_uptrend_gives_long_weight_downtrend_gives_zero() -> None:
    """Uptrending asset gets positive weight; downtrending asset gets 0."""
    # A0 = strong uptrend, A1 = strong downtrend, A2 = sideways.
    close = _trending_panel(
        n=500,
        n_assets=3,
        annual_drifts=[0.30, -0.30, 0.0],
        annual_vols=[0.15, 0.15, 0.15],
        seed=2,
    )
    strat = TSMomentum(lookback=126, vol_window=30, target_vol=0.10, rebalance_days=1)
    w = strat.target_weights(close)
    # After full warm-up, look at the steady-state weights (last 100 bars).
    tail = w.iloc[-100:]
    # A0 (uptrend) should be in the book the majority of the time.
    assert (tail["A0"] > 0).mean() > 0.8
    # A1 (downtrend) should be flat the majority of the time.
    assert (tail["A1"] == 0).mean() > 0.8


def test_tsmomentum_vol_scaling_higher_vol_gets_smaller_weight() -> None:
    """Two assets, same positive drift, different vols. Vol-scaled weights
    must put the lower-vol asset at a larger weight, *before* normalization
    is forced by the long-only cap."""
    # Same drift (so both will pass the momentum filter), different vols.
    # Use target_vol low enough that sum(raw_w) < 1 most of the time, so
    # the long-only normalization does NOT kick in and distort the ratio.
    close = _trending_panel(
        n=600,
        n_assets=2,
        annual_drifts=[0.20, 0.20],
        annual_vols=[0.10, 0.40],
        seed=3,
    )
    strat = TSMomentum(
        lookback=126, vol_window=60, target_vol=0.02, rebalance_days=1, max_weight=1.0
    )
    w = strat.target_weights(close)
    # Steady state: last 100 bars where both signals are presumably long.
    tail = w.iloc[-100:]
    both_long = (tail["A0"] > 0) & (tail["A1"] > 0)
    assert both_long.mean() > 0.5, "test setup failed: need overlap of both-long bars"
    ratio = (tail["A0"] / tail["A1"]).where(both_long).dropna()
    # A0 has 1/4 the vol of A1, so its raw_w should be ~4x. Allow wide
    # tolerance for finite-sample realized-vol noise.
    assert ratio.median() > 2.0


def test_tsmomentum_handles_leading_nan_close() -> None:
    """Leading-NaN columns (asset not yet listed) yield 0 weight in the
    pre-listing window — not NaN, not crash."""
    close = _trending_panel(n=400, n_assets=2, seed=4)
    close.iloc[:80, 0] = np.nan
    strat = TSMomentum(lookback=63, vol_window=30, target_vol=0.10, rebalance_days=5)
    w = strat.target_weights(close)
    assert not w.isna().any().any()
    # Pre-listing region must have zero weight on the unlisted asset.
    assert (w.iloc[:80, 0] == 0).all()


def test_tsmomentum_no_lookahead() -> None:
    """Causality test: weights for the first 300 bars must be identical
    whether the input is truncated at 300 or has the full 400 bars."""
    close = _trending_panel(n=400, n_assets=3, seed=5)
    strat = TSMomentum(lookback=63, vol_window=30, target_vol=0.10, rebalance_days=5)
    w_full = strat.target_weights(close)
    w_short = strat.target_weights(close.iloc[:300])
    pd.testing.assert_frame_equal(
        w_full.iloc[:300].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_names=False,
    )


def test_tsmomentum_rebalance_cadence_makes_step_function() -> None:
    """With ``rebalance_days=10`` weights should be constant within each
    10-bar block (after the first warm-up rebalance)."""
    close = _trending_panel(n=400, n_assets=2, seed=6)
    strat = TSMomentum(lookback=63, vol_window=30, target_vol=0.10, rebalance_days=10)
    w = strat.target_weights(close)
    # After warm-up the diff within a block (positions 1..9 within a window
    # of 10) should be exactly zero.
    diffs = w.diff().abs().sum(axis=1).iloc[150:]
    # Every 10th bar can have a change; others must be 0.
    expected_change_idx = np.arange(150, 400) % 10 == 0
    nonzero_idx = diffs.to_numpy() > 1e-12
    # All changes must coincide with a rebalance bar (subset relation).
    assert (nonzero_idx & ~expected_change_idx).sum() == 0


def test_tsmomentum_skip_month_changes_signal_correctly() -> None:
    """Asness 12-2 (``skip=21``) on a path that rallies then dips at the end:
    without skip, the recent dip pushes the 12M return down; with skip=21,
    we look at the path *excluding* the last month and stay long."""
    # 252 days of strong uptrend, then 21 days of sharp drop. With no
    # skip, the end of the path may flash bearish; with skip=21 we
    # measure the rally to t-21, which is still strongly positive.
    n = 252 + 21 + 10  # +10 so we have post-warmup bars to inspect
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    rng = np.random.default_rng(123)
    # Modest uptrend (so close[-1] / close[-lookback] can plausibly turn
    # negative when the recent crash is included) + tiny noise to give the
    # rolling vol something to bite on (deterministic linspace has zero
    # rolling stdev, which would short-circuit the vol-scaled weight).
    base = 100 * np.exp(np.linspace(0, 0.20, 252) + rng.normal(0, 0.005, 252))
    crash = base[-1] * np.exp(np.linspace(0, -0.35, 21 + 10) + rng.normal(0, 0.005, 21 + 10))
    close = pd.DataFrame({"X": np.r_[base, crash]}, index=idx)

    no_skip = TSMomentum(
        lookback=252, vol_window=20, target_vol=0.10, rebalance_days=1
    ).target_weights(close)
    with_skip = TSMomentum(
        lookback=252, vol_window=20, target_vol=0.10, rebalance_days=1, skip=21
    ).target_weights(close)
    # Look at the final bar. The no-skip lookback spans (-252, 0) which
    # includes the crash; the skip=21 lookback spans (-273, -21) which
    # excludes it.
    assert with_skip.iloc[-1, 0] > 0
    assert no_skip.iloc[-1, 0] == 0


def test_tsmomentum_integrates_with_portfolio_engine() -> None:
    """End-to-end smoke test through ``PortfolioEngine``."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    close = _trending_panel(n=600, n_assets=3, seed=7)
    strat = TSMomentum(lookback=126, vol_window=30, target_vol=0.10, rebalance_days=5)
    w = strat.target_weights(close)
    res = PortfolioEngine(init_cash=10_000.0, fees_bps=2.0, periods_per_year=252).run(close, w)
    assert len(res.equity) == len(close)
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
