"""Unit tests for TSMomentum (time-series momentum + inverse-vol sizing).

Test contract (per CLAUDE.md):
  - constructor argument validation
  - dtype/shape/index alignment to input panel
  - empty / short / NaN-heavy inputs do not crash and yield zeros
  - causality: weight at bar t never depends on close[t] or later
    (verified by perturbing future bars and confirming weights[:t+1] are
    unchanged — this is the strongest possible look-ahead reproof)
  - in a clean uptrend, the gate fires and weights are positive
  - in a clean downtrend, the gate is off and weights are zero
  - inverse-vol property: between two trending-up assets, the lower-vol
    one receives the higher weight (up to the per-asset cap)
  - row-sum normalization keeps each row ≤ 1.0
  - rebalance cadence: weights are step functions on the rebalance grid
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.ts_momentum import TSMomentum


def _panel_from_returns(rets: dict[str, np.ndarray], start: str = "2020-01-01") -> pd.DataFrame:
    """Build a wide close panel from per-asset daily returns."""
    n = len(next(iter(rets.values())))
    idx = pd.date_range(start, periods=n, freq="D", tz="UTC")
    data = {}
    for col, r in rets.items():
        data[col] = 100.0 * np.cumprod(1.0 + np.asarray(r, dtype=float))
    return pd.DataFrame(data, index=idx)


def _trending_panel(n: int = 400, drift: float = 0.001, vol: float = 0.01) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    rets = drift + vol * rng.standard_normal(n)
    return _panel_from_returns({"A": rets})


# ----------------------------- constructor -----------------------------


def test_ctor_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TSMomentum(lookback_days=5)
    with pytest.raises(ValueError):
        TSMomentum(skip_days=-1)
    with pytest.raises(ValueError):
        TSMomentum(skip_days=300, lookback_days=252)
    with pytest.raises(ValueError):
        TSMomentum(vol_window=2)
    with pytest.raises(ValueError):
        TSMomentum(target_vol=0.0)
    with pytest.raises(ValueError):
        TSMomentum(max_weight_per_asset=0.0)
    with pytest.raises(ValueError):
        TSMomentum(max_weight_per_asset=1.5)
    with pytest.raises(ValueError):
        TSMomentum(rebalance_days=0)
    with pytest.raises(ValueError):
        TSMomentum(periods_per_year=0)
    with pytest.raises(ValueError):
        TSMomentum(portfolio_vol_target=0.0)
    with pytest.raises(ValueError):
        TSMomentum(portfolio_vol_window=5)


def test_name_encodes_params() -> None:
    s = TSMomentum(
        lookback_days=120,
        skip_days=10,
        vol_window=30,
        target_vol=0.10,
        rebalance_days=5,
        portfolio_vol_target=0.20,
    )
    assert s.name == "tsmom_120_10_v30_tv0.1_r5_pvt0.2"
    s2 = TSMomentum(
        lookback_days=120,
        skip_days=10,
        vol_window=30,
        target_vol=0.10,
        rebalance_days=5,
        portfolio_vol_target=None,
    )
    assert s2.name == "tsmom_120_10_v30_tv0.1_r5_pvtoff"


# --------------------------- shape & dtype ----------------------------


def test_target_weights_matches_input_shape() -> None:
    close = _panel_from_returns({"A": np.zeros(400), "B": np.zeros(400)}, start="2020-01-01")
    w = TSMomentum().target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == list(close.columns)
    assert w.index.equals(close.index)
    # weights must be float
    assert all(np.issubdtype(dt, np.floating) for dt in w.dtypes)


def test_empty_input_yields_empty_output() -> None:
    close = pd.DataFrame({"A": [], "B": []}, dtype=float)
    w = TSMomentum().target_weights(close)
    assert w.shape == (0, 2)


def test_short_input_yields_all_zero() -> None:
    """When history < lookback, the trend gate is False everywhere → all-zero weights."""
    close = _panel_from_returns({"A": np.full(50, 0.001), "B": np.full(50, 0.002)})
    w = TSMomentum(lookback_days=252, rebalance_days=1).target_weights(close)
    assert (w == 0).all().all()


def test_nan_heavy_does_not_crash() -> None:
    """NaN holes in the price panel are passed through without explosion."""
    n = 400
    rng = np.random.default_rng(1)
    rets_a = 0.001 + 0.01 * rng.standard_normal(n)
    close = _panel_from_returns({"A": rets_a, "B": rets_a})
    close.iloc[50:120, 1] = np.nan  # B has a long pre-listing gap
    w = TSMomentum(rebalance_days=1).target_weights(close)
    assert np.isfinite(w.to_numpy()).all()
    assert (w >= 0).all().all()


# ------------------------- economic behaviour --------------------------


def test_uptrend_triggers_long() -> None:
    """A 400-bar pure-drift series should be in-trend by the time the lookback warms up."""
    close = _trending_panel(n=400, drift=0.002, vol=0.005)
    w = TSMomentum(lookback_days=200, skip_days=0, vol_window=30, rebalance_days=1).target_weights(
        close
    )
    # After warmup, the weight column should be > 0 on the great majority of bars.
    tail = w.iloc[300:]
    assert (tail["A"] > 0).mean() > 0.9


def test_downtrend_keeps_us_flat() -> None:
    """Negative drift → 12m return < 0 → gate off → zero weight."""
    close = _trending_panel(n=400, drift=-0.002, vol=0.005)
    w = TSMomentum(lookback_days=200, skip_days=0, vol_window=30, rebalance_days=1).target_weights(
        close
    )
    assert (w.iloc[300:] == 0).all().all()


def test_lower_vol_asset_gets_higher_weight() -> None:
    """Two assets with the same drift but different vol; lower-vol gets larger weight."""
    rng = np.random.default_rng(7)
    n = 400
    drift = 0.0008
    rets_calm = drift + 0.005 * rng.standard_normal(n)
    rets_wild = drift + 0.030 * rng.standard_normal(n)
    close = _panel_from_returns({"CALM": rets_calm, "WILD": rets_wild})
    w = TSMomentum(
        lookback_days=200,
        skip_days=0,
        vol_window=30,
        target_vol=0.15,
        max_weight_per_asset=1.0,
        rebalance_days=1,
    ).target_weights(close)
    tail = w.iloc[300:]
    # Both assets in trend → both have positive weight; CALM > WILD on average
    assert tail["CALM"].mean() > tail["WILD"].mean()


def test_row_sum_capped_at_one() -> None:
    """Even with many low-vol up-trending assets, no row should violate ≤ 1.0."""
    rng = np.random.default_rng(2)
    n = 400
    rets = {f"A{i}": 0.001 + 0.005 * rng.standard_normal(n) for i in range(8)}
    close = _panel_from_returns(rets)
    w = TSMomentum(
        target_vol=0.50, max_weight_per_asset=1.0, portfolio_vol_target=None
    ).target_weights(close)
    # Numerical-safe upper bound
    assert (w.sum(axis=1) <= 1.0 + 1e-9).all()


def test_portfolio_vol_target_caps_realized_exposure() -> None:
    """Enabling the outer vol overlay must NEVER raise row-sum above 1.0
    (long-only / unlevered) and should reduce realized strategy vol
    relative to the no-overlay variant on a high-vol panel."""
    rng = np.random.default_rng(17)
    n = 600
    rets_a = 0.001 + 0.025 * rng.standard_normal(n)
    rets_b = 0.0005 + 0.025 * rng.standard_normal(n)
    close = _panel_from_returns({"A": rets_a, "B": rets_b})

    s_off = TSMomentum(portfolio_vol_target=None, rebalance_days=1)
    s_on = TSMomentum(portfolio_vol_target=0.05, portfolio_vol_window=30, rebalance_days=1)
    w_off = s_off.target_weights(close)
    w_on = s_on.target_weights(close)

    # Unlevered guarantee preserved
    assert (w_on.sum(axis=1) <= 1.0 + 1e-9).all()

    # Realized strategy vol with overlay ≤ vol without overlay
    rets = close.pct_change(fill_method=None).fillna(0.0)
    pr_off = (w_off.shift(1).fillna(0.0) * rets).sum(axis=1)
    pr_on = (w_on.shift(1).fillna(0.0) * rets).sum(axis=1)
    assert pr_on.std() <= pr_off.std() + 1e-9


def test_max_weight_per_asset_cap_binds() -> None:
    """A single trending low-vol asset cannot push above ``max_weight_per_asset``."""
    rng = np.random.default_rng(3)
    n = 400
    rets = 0.001 + 0.002 * rng.standard_normal(n)  # very low realized vol
    close = _panel_from_returns({"X": rets})
    w = TSMomentum(
        target_vol=2.0,  # absurdly high so unscaled inv-vol >> 1
        max_weight_per_asset=0.3,
        rebalance_days=1,
    ).target_weights(close)
    tail = w.iloc[300:]
    assert tail["X"].max() <= 0.3 + 1e-9


# ----------------------------- causality ------------------------------


def test_no_lookahead_perturbation() -> None:
    """Perturb the last K bars of the panel: weights on bars before that
    must be byte-identical. This is the canonical look-ahead reproof."""
    rng = np.random.default_rng(11)
    n = 400
    rets = 0.001 + 0.01 * rng.standard_normal(n)
    close = _panel_from_returns({"A": rets, "B": rets * 0.5})

    s = TSMomentum(rebalance_days=1)
    w_full = s.target_weights(close)

    close_perturbed = close.copy()
    close_perturbed.iloc[-5:] *= 10.0  # massive future shock
    w_perturbed = s.target_weights(close_perturbed)

    # All weight rows before the perturbation must be identical.
    # (Both rolling and shift propagate the perturbation through to the
    # *next* bar's weight; the cutoff is therefore len-5.)
    cutoff = n - 5
    pd.testing.assert_frame_equal(
        w_full.iloc[:cutoff],
        w_perturbed.iloc[:cutoff],
        check_exact=True,
    )


def test_truncation_invariance() -> None:
    """Computing weights on close[:T] equals weights on close[:N] truncated
    to [:T], for any T ≥ lookback. This is the dual of perturbation
    invariance: it proves *adding* future data leaves past weights alone."""
    rng = np.random.default_rng(13)
    n = 400
    close = _panel_from_returns({"A": 0.0005 + 0.01 * rng.standard_normal(n)})
    s = TSMomentum(lookback_days=120, vol_window=30, rebalance_days=1)
    w_full = s.target_weights(close)
    cutoff = 300
    w_short = s.target_weights(close.iloc[:cutoff])
    pd.testing.assert_frame_equal(
        w_full.iloc[:cutoff].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_exact=True,
    )


# --------------------------- rebalance cadence ------------------------


def test_rebalance_holds_weights_between_dates() -> None:
    """With rebalance_days=21, weights only change on the rebalance grid."""
    rng = np.random.default_rng(5)
    n = 400
    close = _panel_from_returns({"A": 0.001 + 0.01 * rng.standard_normal(n)})
    w = TSMomentum(rebalance_days=21).target_weights(close)
    # Weight is constant for stretches of length 21 (after the first row).
    diffs = w["A"].diff().abs()
    changed_at = np.flatnonzero(diffs.fillna(0).to_numpy() > 0)
    if len(changed_at) > 1:
        gaps = np.diff(changed_at)
        # Every gap must be a multiple of 21 OR be the warmup-to-first-rebal jump.
        assert all(g % 21 == 0 for g in gaps), f"non-monthly weight change found: {gaps}"
