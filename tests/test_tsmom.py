"""Unit tests for TSMOMLong.

Test contract (per CLAUDE.md):
  - argument validation
  - empty / short / NaN-heavy panels do not crash
  - row sums respect ``max_gross`` ceiling
  - causality: appending future bars never changes past weights
  - sign correctness: synthetic uptrend → long; downtrend → flat
  - inverse-vol: high-vol asset gets a smaller weight than low-vol
    when both are bullish
  - rebalance cadence: weights are constant between rebalance bars
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.tsmom import TSMOMLong


def _flat_panel(n: int = 400, n_assets: int = 3, price: float = 100.0) -> pd.DataFrame:
    idx = pd.date_range("2022-01-01", periods=n, freq="D", tz="UTC")
    cols = [f"ASSET_{i}" for i in range(n_assets)]
    return pd.DataFrame(price, index=idx, columns=cols, dtype=float)


def _trending_panel(
    n: int = 400, drift: float = 0.001, n_assets: int = 2, seed: int = 0
) -> pd.DataFrame:
    """Geometric brownian motion with a positive drift."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2022-01-01", periods=n, freq="D", tz="UTC")
    cols = [f"ASSET_{i}" for i in range(n_assets)]
    rets = rng.normal(loc=drift, scale=0.01, size=(n, n_assets))
    prices = 100.0 * np.exp(np.cumsum(rets, axis=0))
    return pd.DataFrame(prices, index=idx, columns=cols)


# ---------------------------------------------------------------- arg validation


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TSMOMLong(lookback_days=10)
    with pytest.raises(ValueError):
        TSMOMLong(skip_days=-1)
    with pytest.raises(ValueError):
        TSMOMLong(lookback_days=100, skip_days=200)
    with pytest.raises(ValueError):
        TSMOMLong(vol_window=0)
    with pytest.raises(ValueError):
        TSMOMLong(rebalance_days=0)
    with pytest.raises(ValueError):
        TSMOMLong(vol_target=0.0)
    with pytest.raises(ValueError):
        TSMOMLong(max_gross=-0.1)
    with pytest.raises(ValueError):
        TSMOMLong(periods_per_year=0)


# ------------------------------------------------------------------- shape/dtype


def test_target_weights_shape_matches_input() -> None:
    s = TSMOMLong(lookback_days=60, skip_days=5, vol_window=20, rebalance_days=5)
    panel = _trending_panel(n=300, n_assets=4)
    w = s.target_weights(panel)
    assert w.shape == panel.shape
    assert list(w.columns) == list(panel.columns)
    assert w.index.equals(panel.index)
    # Every entry must be a finite non-negative float (long-only).
    assert np.isfinite(w.values).all()
    assert (w.values >= -1e-12).all()


def test_assets_subset_zeros_other_columns() -> None:
    s = TSMOMLong(
        lookback_days=60,
        skip_days=5,
        vol_window=20,
        rebalance_days=5,
        assets=["ASSET_0"],
    )
    panel = _trending_panel(n=300, n_assets=3)
    w = s.target_weights(panel)
    # Non-traded columns should be uniformly zero.
    assert (w["ASSET_1"] == 0).all()
    assert (w["ASSET_2"] == 0).all()


# -------------------------------------------------------------- edge / safety


def test_short_input_does_not_crash() -> None:
    """Series shorter than the windows: weights should be all zero, no error."""
    s = TSMOMLong(lookback_days=252, skip_days=21, vol_window=63, rebalance_days=21)
    panel = _flat_panel(n=20, n_assets=2)
    w = s.target_weights(panel)
    assert (w.values == 0).all()


def test_constant_panel_yields_zero_weights() -> None:
    """No volatility, no return → momentum is exactly zero (not > 0)."""
    s = TSMOMLong(lookback_days=60, skip_days=5, vol_window=20, rebalance_days=5)
    panel = _flat_panel(n=300, n_assets=3)
    w = s.target_weights(panel)
    assert (w.values == 0).all()


def test_nan_in_panel_does_not_crash() -> None:
    """Leading NaNs (asset not yet listed) → that asset stays at weight 0
    until enough history accumulates."""
    s = TSMOMLong(lookback_days=60, skip_days=5, vol_window=20, rebalance_days=5)
    panel = _trending_panel(n=300, n_assets=2)
    panel.iloc[:150, 1] = np.nan  # second asset only listed midway through
    w = s.target_weights(panel)
    assert np.isfinite(w.values).all()
    # Before listing, weight on ASSET_1 must be zero.
    assert (w.iloc[:150, 1] == 0).all()


# ----------------------------------------------------------- gross-cap discipline


def test_row_sum_never_exceeds_max_gross() -> None:
    """The long-only gross cap is a hard contract."""
    s = TSMOMLong(
        lookback_days=60,
        skip_days=5,
        vol_window=20,
        rebalance_days=5,
        vol_target=0.30,  # large per-leg target so cap binds
        max_gross=1.0,
    )
    panel = _trending_panel(n=400, n_assets=5, drift=0.002, seed=1)
    w = s.target_weights(panel)
    row_sum = w.sum(axis=1)
    assert (row_sum <= 1.0 + 1e-9).all()


def test_max_gross_can_be_below_one() -> None:
    s = TSMOMLong(
        lookback_days=60,
        skip_days=5,
        vol_window=20,
        rebalance_days=5,
        vol_target=0.30,
        max_gross=0.5,
    )
    panel = _trending_panel(n=400, n_assets=5, drift=0.002, seed=2)
    w = s.target_weights(panel)
    assert (w.sum(axis=1) <= 0.5 + 1e-9).all()


# -------------------------------------------------- sign correctness (uptrend / downtrend)


def test_uptrend_panel_eventually_takes_long_exposure() -> None:
    """Strong upward drift → past 12-1 momentum is positive on later bars,
    so the strategy goes long."""
    s = TSMOMLong(lookback_days=60, skip_days=5, vol_window=20, rebalance_days=5)
    panel = _trending_panel(n=400, n_assets=3, drift=0.003, seed=3)
    w = s.target_weights(panel)
    # Once enough history, the strategy should be invested most of the time.
    later = w.iloc[200:].sum(axis=1)
    assert (later > 0).mean() > 0.7  # invested on majority of late bars


def test_downtrend_panel_stays_in_cash() -> None:
    """Strong downward drift → past momentum is negative → no long exposure."""
    s = TSMOMLong(lookback_days=60, skip_days=5, vol_window=20, rebalance_days=5)
    panel = _trending_panel(n=400, n_assets=3, drift=-0.003, seed=4)
    w = s.target_weights(panel)
    later = w.iloc[200:].sum(axis=1)
    # Allow occasional noise-driven blips but vast majority must be cash.
    assert (later == 0).mean() > 0.9


# --------------------------------------------------- inverse-vol weighting check


def test_higher_vol_asset_gets_smaller_weight() -> None:
    """When two assets are both bullish, the higher-vol one is sized smaller."""
    rng = np.random.default_rng(5)
    n = 400
    idx = pd.date_range("2022-01-01", periods=n, freq="D", tz="UTC")
    # Both have the same drift → both bullish, but ASSET_HIVOL has 3x the daily vol.
    rets_lo = rng.normal(loc=0.002, scale=0.005, size=n)
    rets_hi = rng.normal(loc=0.002, scale=0.015, size=n)
    panel = pd.DataFrame(
        {
            "LOWVOL": 100 * np.exp(np.cumsum(rets_lo)),
            "HIGHVOL": 100 * np.exp(np.cumsum(rets_hi)),
        },
        index=idx,
    )
    s = TSMOMLong(
        lookback_days=60,
        skip_days=5,
        vol_window=20,
        rebalance_days=5,
        vol_target=0.05,  # small enough that the gross cap rarely binds
        max_gross=1.0,
    )
    w = s.target_weights(panel)
    invested = w.iloc[200:]
    # Restrict to bars where both assets are held to compare apples-to-apples.
    both_held = (invested["LOWVOL"] > 0) & (invested["HIGHVOL"] > 0)
    if both_held.sum() < 20:
        pytest.skip("Synthetic path didn't keep both assets long simultaneously.")
    lo_w = invested.loc[both_held, "LOWVOL"].mean()
    hi_w = invested.loc[both_held, "HIGHVOL"].mean()
    assert lo_w > hi_w, f"low-vol weight {lo_w:.4f} should exceed high-vol {hi_w:.4f}"


# -------------------------------------------------- rebalance cadence behavior


def test_rebalance_holds_weights_between_dates() -> None:
    """Within a 21-day rebalance interval, weights should be constant
    (ffilled from the rebalance bar)."""
    s = TSMOMLong(lookback_days=60, skip_days=5, vol_window=20, rebalance_days=21)
    panel = _trending_panel(n=400, n_assets=3, drift=0.002, seed=6)
    w = s.target_weights(panel)
    # Diff between consecutive rows should be zero except on rebalance bars.
    diffs = w.diff().abs().sum(axis=1)
    rebal_idx = np.arange(len(w)) % 21 == 0
    # On non-rebalance bars (after the warmup), diffs must be ~0.
    non_rebal = ~rebal_idx & (np.arange(len(w)) > 100)
    assert diffs[non_rebal].max() < 1e-12


# -------------------------------------------------------- causality (look-ahead)


def test_appending_future_bars_does_not_change_past_weights() -> None:
    """The defining property of a causal strategy: weights at bar t are
    a deterministic function of close[:t+1] only. Adding bars after t
    must not perturb w[:t+1]."""
    s = TSMOMLong(lookback_days=60, skip_days=5, vol_window=20, rebalance_days=5)
    panel_long = _trending_panel(n=400, n_assets=3, drift=0.001, seed=7)
    panel_short = panel_long.iloc[:300].copy()
    w_long = s.target_weights(panel_long)
    w_short = s.target_weights(panel_short)
    # The first 300 rows of the long-panel weights must match the short-panel
    # weights exactly. (They share the same index/columns shape there.)
    pd.testing.assert_frame_equal(
        w_long.iloc[:300].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_exact=False,
        atol=1e-12,
    )
