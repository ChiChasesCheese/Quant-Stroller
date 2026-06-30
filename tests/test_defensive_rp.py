"""Unit tests for DefensiveRiskParity.

Contract (per CLAUDE.md):
  - dtype/shape, UTC index
  - empty / NaN-heavy input does not crash
  - causality: signal at bar t never depends on close[t+1] (truncation invariance)
  - hand-computed reference: inverse-vol math matches the formula
  - argument validation
  - graceful degradation when an asset is missing from the panel
  - optional trend filter behaves as documented (zero leg below SMA, all-cash if all below)
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.defensive_rp import DEFAULT_ASSETS, DefensiveRiskParity


def _wide_panel(n: int, cols: list[str], seed: int = 0) -> pd.DataFrame:
    """A wide close panel with random-walk prices on a UTC daily index."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    data: dict[str, pd.Series] = {}
    for i, c in enumerate(cols):
        steps = rng.normal(0, 1, n) * (0.5 + 0.3 * i)  # different vols per asset
        data[c] = pd.Series(100 + np.cumsum(steps), index=idx)
    return pd.DataFrame(data)


# -------------------------- argument validation --------------------------


def test_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        DefensiveRiskParity(vol_window=5)
    with pytest.raises(ValueError):
        DefensiveRiskParity(rebalance_days=0)
    with pytest.raises(ValueError):
        DefensiveRiskParity(trend_window=5)
    with pytest.raises(ValueError):
        DefensiveRiskParity(assets=())


def test_default_assets() -> None:
    s = DefensiveRiskParity()
    assert s.assets == DEFAULT_ASSETS
    assert s.name == "defensive_rp"


# -------------------------- shape/dtype --------------------------


def test_output_shape_matches_input_and_long_only() -> None:
    cols = ["GLD", "TLT", "XLU", "SPY"]  # SPY present but NOT in defaults
    close = _wide_panel(300, cols)
    w = DefensiveRiskParity(vol_window=21, rebalance_days=1).target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == list(close.columns)
    # SPY never gets weight (not in the configured universe)
    assert (w["SPY"] == 0.0).all()
    # All weights in [0, 1] and per-row sum ≤ 1 + tiny tol (long-only, no leverage)
    assert (w.to_numpy() >= 0.0).all()
    assert (w.to_numpy() <= 1.0 + 1e-9).all()
    assert (w.sum(axis=1) <= 1.0 + 1e-9).all()


def test_empty_panel_returns_empty_frame() -> None:
    close = pd.DataFrame(columns=["GLD", "TLT", "XLU"])
    w = DefensiveRiskParity().target_weights(close)
    assert w.shape == close.shape


def test_no_overlap_universe_yields_all_zero_weights() -> None:
    cols = ["AAPL", "MSFT"]  # none of DEFAULT_ASSETS present
    close = _wide_panel(200, cols)
    w = DefensiveRiskParity().target_weights(close)
    assert w.shape == close.shape
    assert (w == 0.0).all().all()


def test_leading_nan_does_not_crash() -> None:
    """Asset-not-yet-listed pattern: leading NaNs on one column must not crash and
    must not produce non-zero weight while the asset has no data."""
    cols = ["GLD", "TLT", "XLU"]
    close = _wide_panel(300, cols, seed=1)
    close.iloc[:100, close.columns.get_loc("TLT")] = np.nan
    w = DefensiveRiskParity(vol_window=21, rebalance_days=1).target_weights(close)
    # During the NaN region TLT must be zero
    assert (w.iloc[:100]["TLT"] == 0.0).all()


# -------------------------- math reference --------------------------


def test_inverse_vol_math_matches_formula() -> None:
    """Hand-compute the inverse-vol weight on a few late bars and check equality.
    Uses rebalance_days=1 to remove the gating step and isolate the math."""
    cols = ["GLD", "TLT", "XLU"]
    close = _wide_panel(120, cols, seed=2)
    s = DefensiveRiskParity(vol_window=21, rebalance_days=1)
    w = s.target_weights(close)

    rets = close.pct_change()
    vol = rets.rolling(21).std()
    inv = 1.0 / vol
    expected = inv.div(inv.sum(axis=1), axis=0).fillna(0.0)

    # Compare on the last 20 rows where weights are well-defined
    for c in cols:
        pd.testing.assert_series_equal(
            w[c].iloc[-20:],
            expected[c].iloc[-20:],
            check_names=False,
            rtol=1e-12,
            atol=1e-12,
        )


def test_inverse_vol_underweights_higher_vol_asset() -> None:
    """The higher-vol leg must get less weight than the lower-vol leg."""
    idx = pd.date_range("2020-01-01", periods=400, freq="D", tz="UTC")
    rng = np.random.default_rng(7)
    # GLD with vol 1.0, TLT with vol 0.25 (much lower), XLU with vol 0.5
    close = pd.DataFrame(
        {
            "GLD": 100 + np.cumsum(rng.normal(0, 1.0, 400)),
            "TLT": 100 + np.cumsum(rng.normal(0, 0.25, 400)),
            "XLU": 100 + np.cumsum(rng.normal(0, 0.5, 400)),
        },
        index=idx,
    )
    w = DefensiveRiskParity(vol_window=63, rebalance_days=1).target_weights(close)
    last = w.iloc[-1]
    assert last["TLT"] > last["XLU"] > last["GLD"] > 0.0


# -------------------------- causality --------------------------


def test_no_lookahead_truncation_invariance() -> None:
    """Weights at any prefix must be invariant to data appended after it."""
    cols = ["GLD", "TLT", "XLU"]
    close_full = _wide_panel(400, cols, seed=3)
    close_short = close_full.iloc[:300]

    s = DefensiveRiskParity(vol_window=21, rebalance_days=5)
    w_full = s.target_weights(close_full)
    w_short = s.target_weights(close_short)

    pd.testing.assert_frame_equal(
        w_full.iloc[:300].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_names=False,
        rtol=1e-12,
        atol=1e-12,
    )


# -------------------------- rebalance --------------------------


def test_monthly_rebalance_holds_between_bars() -> None:
    """With rebalance_days=21, weights should change only at every 21st bar."""
    cols = ["GLD", "TLT", "XLU"]
    close = _wide_panel(300, cols, seed=4)
    w = DefensiveRiskParity(vol_window=21, rebalance_days=21).target_weights(close)
    changes = w.diff().abs().sum(axis=1) > 1e-12
    # Allow change only on indices that ARE rebalance bars (k*21)
    for i, ch in enumerate(changes):
        if ch:
            assert i % 21 == 0


# -------------------------- trend filter (optional) --------------------------


def test_trend_filter_zeros_leg_below_sma() -> None:
    """If only one leg is above its SMA, all weight goes to that leg."""
    idx = pd.date_range("2020-01-01", periods=400, freq="D", tz="UTC")
    # GLD strictly rising → above SMA after warmup; TLT strictly falling → below;
    # XLU flat → below SMA over the relevant window (SMA ≈ price, never strictly above).
    close = pd.DataFrame(
        {
            "GLD": np.linspace(100, 200, 400),
            "TLT": np.linspace(200, 100, 400),
            "XLU": np.full(400, 100.0),
        },
        index=idx,
    )
    s = DefensiveRiskParity(vol_window=63, rebalance_days=1, trend_window=100)
    w = s.target_weights(close)
    # On the last bar: GLD is above its SMA, TLT below, XLU equals SMA (not strictly above)
    last = w.iloc[-1]
    assert last["GLD"] == pytest.approx(1.0)
    assert last["TLT"] == 0.0
    assert last["XLU"] == 0.0


def test_trend_filter_all_below_yields_all_cash() -> None:
    """When every leg is below its trend SMA, every weight is zero (100% cash)."""
    idx = pd.date_range("2020-01-01", periods=400, freq="D", tz="UTC")
    # All three falling: each leg's close is below its trailing SMA after warmup
    close = pd.DataFrame(
        {
            "GLD": np.linspace(200, 100, 400),
            "TLT": np.linspace(200, 100, 400),
            "XLU": np.linspace(200, 100, 400),
        },
        index=idx,
    )
    s = DefensiveRiskParity(vol_window=63, rebalance_days=1, trend_window=100)
    w = s.target_weights(close)
    # After the SMA warmup is established (~bar 100), every row sums to 0
    assert (w.iloc[150:].sum(axis=1) == 0.0).all()
