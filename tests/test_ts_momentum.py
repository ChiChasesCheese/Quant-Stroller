"""Unit tests for TSMomentum.

Contract (per CLAUDE.md "tests as the spec"):
  - constructor validation
  - shape / dtype / NaN-tolerance on the weights frame
  - long-only sum-to-≤-1 invariant
  - causal: no look-ahead under truncation
  - signal direction matches sign-of-return semantics on a clean ramp
  - flat / constant prices yield zero weights (no vol → no exposure)
  - down-trending asset yields zero weight (sign-of-return is negative)
  - vol-target scaling: doubling vol roughly halves the weight
  - end-to-end run through PortfolioEngine on a synthetic 4-asset panel
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.ts_momentum import TSMomentum


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")


def _flat_panel(n: int, assets: tuple[str, ...], price: float = 100.0) -> pd.DataFrame:
    return pd.DataFrame(price, index=_idx(n), columns=list(assets), dtype=float)


def _ramp_panel(n: int, asset: str, start: float, end: float) -> pd.DataFrame:
    return pd.DataFrame({asset: np.linspace(start, end, n)}, index=_idx(n))


# -----------------------------  Constructor  -----------------------------


def test_rejects_empty_lookbacks() -> None:
    with pytest.raises(ValueError):
        TSMomentum(lookbacks=())


def test_rejects_short_lookback() -> None:
    with pytest.raises(ValueError):
        TSMomentum(lookbacks=(1, 10))


def test_rejects_bad_vol_window() -> None:
    with pytest.raises(ValueError):
        TSMomentum(vol_window=2)


def test_rejects_bad_target_vol() -> None:
    with pytest.raises(ValueError):
        TSMomentum(target_vol_per_asset=0.0)


def test_rejects_bad_max_weight() -> None:
    with pytest.raises(ValueError):
        TSMomentum(max_weight_per_asset=0.0)
    with pytest.raises(ValueError):
        TSMomentum(max_weight_per_asset=1.5)


def test_rejects_bad_rebalance() -> None:
    with pytest.raises(ValueError):
        TSMomentum(rebalance_days=0)


# ------------------------------  Shape / dtype  --------------------------


def test_weights_shape_matches_close() -> None:
    close = _flat_panel(400, ("A", "B", "C"))
    # Make A have a ramp so something non-trivial happens.
    close["A"] = np.linspace(100, 200, 400)
    w = TSMomentum().target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == list(close.columns)
    assert w.index.equals(close.index)
    assert w.dtypes.eq(float).all()


def test_weights_sum_never_exceeds_one() -> None:
    """The long-only contract: each row sums to a value in [0, 1.0+eps]."""
    rng = np.random.default_rng(0)
    n = 500
    cols = ("A", "B", "C", "D", "E")
    panel = pd.DataFrame(index=_idx(n), columns=list(cols), dtype=float)
    for c in cols:
        # Mild trend with noise per asset
        panel[c] = 100 + np.cumsum(rng.normal(0.05, 1.0, n))
    w = TSMomentum().target_weights(panel)
    row_sums = w.sum(axis=1)
    # Floating-point slack
    assert (row_sums <= 1.0 + 1e-9).all()
    assert (row_sums >= -1e-9).all()


# ----------------------------  Signal direction  -------------------------


def test_flat_prices_yield_zero_weight() -> None:
    """A constant series has zero return → sign is zero → no exposure."""
    close = _flat_panel(400, ("A",), price=100.0)
    w = TSMomentum(lookbacks=(10, 20)).target_weights(close)
    assert (w["A"].abs() < 1e-12).all()


def test_downtrending_asset_gets_zero_weight() -> None:
    """A monotonically falling asset has negative return at every horizon
    once history fills → score = -1 → clipped to 0 → weight 0."""
    close = _ramp_panel(400, "DOWN", start=200.0, end=50.0)
    w = TSMomentum(lookbacks=(20, 60, 120)).target_weights(close)
    tail = w["DOWN"].iloc[300:]  # well past all lookback windows
    assert (tail.abs() < 1e-12).all()


def test_uptrending_asset_gets_positive_weight() -> None:
    """A clean monotone ramp must receive *some* positive weight once all
    lookbacks have fired."""
    close = _ramp_panel(400, "UP", start=50.0, end=200.0)
    w = TSMomentum(lookbacks=(20, 60, 120), vol_window=20, rebalance_days=1).target_weights(close)
    tail = w["UP"].iloc[300:]
    assert (tail > 0).any()


# --------------------------  Per-asset vol scaling  ----------------------


def test_higher_vol_lowers_weight() -> None:
    """Two synthetic ramps with identical sign but different vol: the
    higher-vol asset must receive a strictly smaller weight when both
    are in a positive trend.

    We tag the two assets with the same drift but different noise level.
    """
    rng_a = np.random.default_rng(11)
    rng_b = np.random.default_rng(22)
    n = 400
    drift = np.linspace(0, 50, n)
    a = 100 + drift + rng_a.normal(0, 0.5, n)
    b = 100 + drift + rng_b.normal(0, 5.0, n)
    panel = pd.DataFrame({"LOW_VOL": a, "HIGH_VOL": b}, index=_idx(n))

    strat = TSMomentum(
        lookbacks=(20, 60),
        vol_window=30,
        target_vol_per_asset=0.10,
        max_weight_per_asset=1.0,
        rebalance_days=1,
    )
    w = strat.target_weights(panel)
    # Look only at bars where both are in a positive trend
    tail = w.iloc[200:]
    both_on = (tail["LOW_VOL"] > 0) & (tail["HIGH_VOL"] > 0)
    assert both_on.any()
    assert (tail.loc[both_on, "LOW_VOL"] > tail.loc[both_on, "HIGH_VOL"]).mean() > 0.95


def test_per_asset_cap_holds() -> None:
    """A near-zero-vol uptrender should hit max_weight_per_asset cap, not blow up."""
    close = _ramp_panel(400, "QUIET", start=100.0, end=102.0)
    strat = TSMomentum(
        lookbacks=(20,),
        vol_window=30,
        target_vol_per_asset=0.10,
        max_weight_per_asset=0.30,
        rebalance_days=1,
    )
    w = strat.target_weights(close)
    assert w["QUIET"].max() <= 0.30 + 1e-12


# ------------------------------  Causality  ------------------------------


def test_no_lookahead() -> None:
    """Truncating the input must not change the prefix of the output."""
    rng = np.random.default_rng(7)
    n = 500
    cols = ("A", "B", "C")
    panel = pd.DataFrame(index=_idx(n), columns=list(cols), dtype=float)
    for c in cols:
        panel[c] = 100 + np.cumsum(rng.normal(0.02, 1.0, n))
    strat = TSMomentum(lookbacks=(20, 60), vol_window=30, rebalance_days=21)
    full = strat.target_weights(panel)
    cut = strat.target_weights(panel.iloc[:400])
    pd.testing.assert_frame_equal(
        full.iloc[:400].reset_index(drop=True),
        cut.reset_index(drop=True),
        check_dtype=False,
        check_freq=False,
    )


# -------------------------  Rebalance cadence  ---------------------------


def test_rebalance_freezes_weights_between_dates() -> None:
    """Between rebalance dates, weights must be flat — no daily drift."""
    rng = np.random.default_rng(13)
    n = 500
    cols = ("A", "B")
    panel = pd.DataFrame(index=_idx(n), columns=list(cols), dtype=float)
    for c in cols:
        panel[c] = 100 + np.cumsum(rng.normal(0.05, 1.0, n))
    rb = 21
    strat = TSMomentum(lookbacks=(20,), vol_window=30, rebalance_days=rb)
    w = strat.target_weights(panel)
    # Pick a window between rebalance dates and assert it's constant
    # (after the strategy has warmed up).
    warm = 300
    start = warm - (warm % rb) + 1  # day after a rebal
    end = start + rb - 2  # last day before next rebal
    slab = w.iloc[start:end]
    # Constant per column within the slab
    for c in cols:
        assert slab[c].nunique() <= 1


# --------------------  NaN / leading-NaN robustness  ---------------------


def test_handles_leading_nan() -> None:
    """An asset whose history starts late (NaN prefix) must not crash and
    must have zero weight while its history is NaN."""
    rng = np.random.default_rng(3)
    n = 400
    a = 100 + np.cumsum(rng.normal(0.05, 1.0, n))
    b = np.full(n, np.nan)
    b[150:] = 50 + np.cumsum(rng.normal(0.10, 1.0, n - 150))
    panel = pd.DataFrame({"A": a, "B": b}, index=_idx(n))
    w = TSMomentum(lookbacks=(20, 60), vol_window=30).target_weights(panel)
    assert len(w) == n
    # No weight on B in the NaN region
    assert (w["B"].iloc[:150].abs() < 1e-12).all()


def test_empty_assets_filter_yields_zero_weights() -> None:
    """If ``assets=`` filters to no columns, weights are all zero, no crash."""
    close = _flat_panel(200, ("A", "B"))
    close["A"] = np.linspace(100, 200, 200)
    w = TSMomentum(assets=["nonexistent"]).target_weights(close)
    assert w.shape == close.shape
    assert (w.abs().to_numpy() < 1e-12).all()


# -------------------------  Engine smoke test  ---------------------------


def test_runs_under_portfolio_engine() -> None:
    """End-to-end pipeline: strategy → engine → metrics — must run clean."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    rng = np.random.default_rng(42)
    n = 600
    cols = ("A", "B", "C", "D")
    panel = pd.DataFrame(index=_idx(n), columns=list(cols), dtype=float)
    for i, c in enumerate(cols):
        # Different drifts and vols per asset
        drift = (i - 1.5) * 0.05
        vol = 0.5 + 0.3 * i
        panel[c] = 100 + np.cumsum(rng.normal(drift, vol, n))

    strat = TSMomentum(
        lookbacks=(20, 60, 120),
        vol_window=30,
        target_vol_per_asset=0.10,
        rebalance_days=21,
    )
    w = strat.target_weights(panel)
    engine = PortfolioEngine(init_cash=100_000.0, fees_bps=5.0, periods_per_year=252)
    res = engine.run(panel, w)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
