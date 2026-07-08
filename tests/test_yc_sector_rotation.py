"""YieldCurveSectorRotation: behavior spec.

The strategy is a *long-short* sector rotator driven by the term-spread
z-score, so it does not satisfy the ``PortfolioStrategy`` long-only contract
(``tests/test_portfolio_strategy_contract.py``). Its own contract is here:

- **shape**: output aligned to the sector price panel, all sector cols zero
  when the signal is not yet warm.
- **dollar-neutrality**: row weights sum to ~ 0 whenever the signal is warm.
- **gross exposure**: bounded by ``gross_target`` x |sigma|; capped at
  ``gross_target`` when sigma saturates at ±1.
- **causality**: truncating data after date t must not change any weight up
  to and including t.
- **known-math parity**: a *constructed* term-spread series with a known
  z-score at date t must produce weights that match hand-calculated values.
- **regime response**: extreme-negative curve → OW defensives / UW
  cyclicals; extreme-positive curve → OW cyclicals / UW defensives.
- **empty / NaN inputs**: return an all-zero panel without raising.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.yc_sector_rotation import (
    YieldCurveSectorRotation,
    yc_sector_signal_fn,
)

_ALL_SECTORS = (
    *YieldCurveSectorRotation.CYCLICALS,
    *YieldCurveSectorRotation.DEFENSIVES,
)


def _sector_prices(n: int = 3000, seed: int = 0) -> pd.DataFrame:
    """Positive random-walk price panel over all 9 SPDR sectors."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2005-01-01", periods=n, freq="B", tz="UTC")
    steps = rng.normal(0.0004, 0.012, size=(n, len(_ALL_SECTORS)))
    prices = 100.0 * np.exp(np.cumsum(steps, axis=0))
    return pd.DataFrame(prices, index=idx, columns=list(_ALL_SECTORS))


def _term_spread(index: pd.DatetimeIndex, seed: int = 1) -> pd.Series:
    """Realistic-shape term-spread series: mean 1.0, occasional inversions."""
    rng = np.random.default_rng(seed)
    n = len(index)
    # AR(1) around mean 1.0 with occasional excursions to negative territory
    x = np.zeros(n)
    for t in range(1, n):
        x[t] = 0.995 * x[t - 1] + rng.normal(0.0, 0.03)
    # slow cyclical component that drives the sign
    cycle = 1.2 * np.sin(np.arange(n) * 2 * np.pi / (252 * 4))
    return pd.Series(1.0 + x + cycle, index=index, name="term_spread")


# --------------------------------------------------------------------------- #
# construction / validation
# --------------------------------------------------------------------------- #
def test_construction_valid_defaults() -> None:
    ts = _term_spread(pd.date_range("2005-01-01", periods=100, freq="B", tz="UTC"))
    strat = YieldCurveSectorRotation(ts)
    assert strat.name == "yc_sector_rotation"
    assert strat.z_window == 1260
    assert strat.rebalance_days == 21
    assert strat.gross_target == 1.0


def test_rejects_bad_z_window() -> None:
    ts = _term_spread(pd.date_range("2005-01-01", periods=100, freq="B", tz="UTC"))
    with pytest.raises(ValueError, match="z_window"):
        YieldCurveSectorRotation(ts, z_window=30)


def test_rejects_bad_rebalance_days() -> None:
    ts = _term_spread(pd.date_range("2005-01-01", periods=100, freq="B", tz="UTC"))
    with pytest.raises(ValueError, match="rebalance_days"):
        YieldCurveSectorRotation(ts, rebalance_days=0)


def test_rejects_non_series_term_spread() -> None:
    with pytest.raises(TypeError, match="Series"):
        YieldCurveSectorRotation([0.5, 1.0, 1.5])  # type: ignore[arg-type]


def test_rejects_nonpositive_gross_target() -> None:
    ts = _term_spread(pd.date_range("2005-01-01", periods=100, freq="B", tz="UTC"))
    with pytest.raises(ValueError, match="gross_target"):
        YieldCurveSectorRotation(ts, gross_target=0.0)


# --------------------------------------------------------------------------- #
# shape & dtype
# --------------------------------------------------------------------------- #
def test_output_shape_matches_close() -> None:
    close = _sector_prices()
    ts = _term_spread(close.index)
    strat = YieldCurveSectorRotation(ts, z_window=252)
    w = strat.target_weights(close)
    assert w.shape == close.shape
    assert list(w.columns) == list(close.columns)
    assert w.index.equals(close.index)
    assert w.dtypes.apply(lambda t: t == np.float64).all()


def test_all_finite() -> None:
    close = _sector_prices()
    ts = _term_spread(close.index)
    strat = YieldCurveSectorRotation(ts, z_window=252)
    w = strat.target_weights(close)
    assert np.isfinite(w.to_numpy()).all()


# --------------------------------------------------------------------------- #
# core contracts: dollar-neutrality & gross bound
# --------------------------------------------------------------------------- #
def test_dollar_neutral_when_signal_warm() -> None:
    """Once the z-window is filled, each row of weights sums to zero."""
    close = _sector_prices()
    ts = _term_spread(close.index)
    strat = YieldCurveSectorRotation(ts, z_window=252, rebalance_days=1)
    w = strat.target_weights(close)
    # after the warmup, sums are (numerically) zero
    warmed = w.iloc[400:]
    row_sums = warmed.sum(axis=1).to_numpy()
    assert np.abs(row_sums).max() < 1e-10, f"max |row sum| = {np.abs(row_sums).max()}"


def test_gross_exposure_bounded_by_gross_target() -> None:
    close = _sector_prices()
    ts = _term_spread(close.index)
    strat = YieldCurveSectorRotation(ts, z_window=252, gross_target=1.0, rebalance_days=1)
    w = strat.target_weights(close)
    # at any bar, sum|w| <= gross_target (because |sigma| <= 1)
    gross = w.abs().sum(axis=1).to_numpy()
    assert gross.max() <= 1.0 + 1e-9


def test_gross_target_scales_linearly() -> None:
    close = _sector_prices()
    ts = _term_spread(close.index)
    a = YieldCurveSectorRotation(ts, z_window=252, gross_target=1.0, rebalance_days=1)
    b = YieldCurveSectorRotation(ts, z_window=252, gross_target=2.0, rebalance_days=1)
    wa = a.target_weights(close)
    wb = b.target_weights(close)
    np.testing.assert_allclose(2.0 * wa.to_numpy(), wb.to_numpy(), atol=1e-12)


# --------------------------------------------------------------------------- #
# causality
# --------------------------------------------------------------------------- #
def test_truncation_invariance() -> None:
    """Deleting data after date t must not change any weight at or before t."""
    close = _sector_prices()
    ts = _term_spread(close.index)
    strat = YieldCurveSectorRotation(ts, z_window=252, rebalance_days=1)
    full = strat.target_weights(close)
    k = len(close) - 60
    # For truncation to actually stress causality, we must ALSO truncate the
    # macro series — a strategy that peeks at future term-spread would silently
    # pass the price truncation test.
    ts_trunc = ts.iloc[:k]
    strat_trunc = YieldCurveSectorRotation(ts_trunc, z_window=252, rebalance_days=1)
    trunc = strat_trunc.target_weights(close.iloc[:k])
    np.testing.assert_allclose(
        full.iloc[:k].to_numpy(),
        trunc.to_numpy(),
        atol=1e-12,
        err_msg="look-ahead detected in yc_sector_rotation",
    )


# --------------------------------------------------------------------------- #
# regime response — hand-constructed signals
# --------------------------------------------------------------------------- #
def test_extreme_positive_z_favors_cyclicals() -> None:
    """When the curve is steeper than +1 stdev, cyclicals are net long
    and defensives are net short."""
    idx = pd.date_range("2005-01-01", periods=1500, freq="B", tz="UTC")
    close = _sector_prices(n=len(idx))
    close.index = idx

    # Build a term-spread series that's mean 1.0 for 5 years, then jumps to
    # 10.0 so z-score is ~+high after the jump. We rebalance daily to see
    # the effect on the last bar.
    ts = pd.Series(1.0, index=idx)
    ts.iloc[-100:] = 10.0
    strat = YieldCurveSectorRotation(ts, z_window=1260, rebalance_days=1, clip_z=1.0)
    w = strat.target_weights(close)
    last = w.iloc[-1]
    for c in YieldCurveSectorRotation.CYCLICALS:
        assert last[c] > 0, f"cyclical {c} should be long, got {last[c]}"
    for d in YieldCurveSectorRotation.DEFENSIVES:
        assert last[d] < 0, f"defensive {d} should be short, got {last[d]}"


def test_extreme_negative_z_favors_defensives() -> None:
    idx = pd.date_range("2005-01-01", periods=1500, freq="B", tz="UTC")
    close = _sector_prices(n=len(idx))
    close.index = idx
    ts = pd.Series(1.0, index=idx)
    ts.iloc[-100:] = -10.0  # deep inversion
    strat = YieldCurveSectorRotation(ts, z_window=1260, rebalance_days=1, clip_z=1.0)
    w = strat.target_weights(close)
    last = w.iloc[-1]
    for c in YieldCurveSectorRotation.CYCLICALS:
        assert last[c] < 0, f"cyclical {c} should be short, got {last[c]}"
    for d in YieldCurveSectorRotation.DEFENSIVES:
        assert last[d] > 0, f"defensive {d} should be long, got {last[d]}"


# --------------------------------------------------------------------------- #
# known-math parity: hand-computed weights on saturated signal
# --------------------------------------------------------------------------- #
def test_hand_computed_weights_at_saturation() -> None:
    """When the signal saturates at +1 (extreme steep curve), the weights are:

    - Cyclicals (6 names): +0.5 * 1 * (1/6) = +1/12 each  → total +0.5
    - Defensives (3 names): +0.5 * 1 * (-1/3) = -1/6 each → total -0.5

    Gross = 1.0, net = 0.0. This is the exact hand-derivation of the formula.
    """
    idx = pd.date_range("2005-01-01", periods=2000, freq="B", tz="UTC")
    close = _sector_prices(n=len(idx))
    close.index = idx
    # A very long constant + short spike ensures the last bar's z >> +1 → clip to +1.
    ts = pd.Series(0.0, index=idx)
    ts.iloc[-30:] = 100.0
    strat = YieldCurveSectorRotation(ts, z_window=1260, rebalance_days=1, clip_z=1.0)
    w = strat.target_weights(close)
    last = w.iloc[-1]

    expected_cyc = 1.0 / 12.0
    expected_def = -1.0 / 6.0
    for c in YieldCurveSectorRotation.CYCLICALS:
        assert abs(last[c] - expected_cyc) < 1e-9, f"{c}: got {last[c]}, want {expected_cyc}"
    for d in YieldCurveSectorRotation.DEFENSIVES:
        assert abs(last[d] - expected_def) < 1e-9, f"{d}: got {last[d]}, want {expected_def}"


# --------------------------------------------------------------------------- #
# rebalance cadence
# --------------------------------------------------------------------------- #
def test_rebalance_gating_holds_weights_between_refresh() -> None:
    """Between rebalance dates, weights are stable even if the signal moves."""
    idx = pd.date_range("2005-01-01", periods=2000, freq="B", tz="UTC")
    close = _sector_prices(n=len(idx))
    close.index = idx
    ts = _term_spread(idx)
    strat = YieldCurveSectorRotation(ts, z_window=252, rebalance_days=21)
    w = strat.target_weights(close)
    # In any 21-bar segment starting at bar 0 of the cycle, all rows are identical.
    warmed = w.iloc[500:]
    for offset in range(0, min(len(warmed), 100), 21):
        segment = warmed.iloc[offset : offset + 21]
        # each column is constant inside the segment
        for col in segment.columns:
            unique_vals = segment[col].round(10).unique()
            assert len(unique_vals) == 1, (
                f"weight {col} not held constant over 21-day segment at offset {offset}: "
                f"{unique_vals}"
            )


# --------------------------------------------------------------------------- #
# empty / NaN edge cases
# --------------------------------------------------------------------------- #
def test_empty_close_panel() -> None:
    idx: pd.DatetimeIndex = pd.DatetimeIndex([], name="ts", tz="UTC")
    close = pd.DataFrame(columns=list(_ALL_SECTORS), index=idx)
    ts = _term_spread(pd.date_range("2005-01-01", periods=100, freq="B", tz="UTC"))
    strat = YieldCurveSectorRotation(ts, z_window=252)
    w = strat.target_weights(close)
    assert w.shape == (0, len(_ALL_SECTORS))


def test_nan_prices_dont_leak_positions() -> None:
    """NaN closes on the first N bars for a sector must mean zero weight there."""
    close = _sector_prices()
    ts = _term_spread(close.index)
    # simulate XLE not listed for the first 500 bars (a real problem for XLK etc.
    # in truly deep history)
    close.loc[close.index[:500], "XLE"] = np.nan
    strat = YieldCurveSectorRotation(ts, z_window=252, rebalance_days=1)
    w = strat.target_weights(close)
    assert (w.iloc[:500]["XLE"] == 0.0).all()
    # once the price appears, weight can be nonzero
    later = w.iloc[500 + 500 :]["XLE"]
    assert (later != 0.0).any()


def test_universe_extras_get_zero_weight() -> None:
    """If close contains non-sector symbols (e.g. SPY, GLD), they must not be
    accidentally weighted — protects against universe contamination."""
    close = _sector_prices()
    close["SPY"] = 100.0
    close["GLD"] = 100.0
    ts = _term_spread(close.index)
    strat = YieldCurveSectorRotation(ts, z_window=252, rebalance_days=1)
    w = strat.target_weights(close)
    assert (w["SPY"] == 0.0).all()
    assert (w["GLD"] == 0.0).all()


# --------------------------------------------------------------------------- #
# signal-fn adapter (harness integration)
# --------------------------------------------------------------------------- #
def test_signal_fn_returns_same_weights_as_class() -> None:
    close = _sector_prices()
    ts = _term_spread(close.index)
    strat = YieldCurveSectorRotation(ts, z_window=252, rebalance_days=1)
    fn = yc_sector_signal_fn(ts, z_window=252, rebalance_days=1)
    w_class = strat.target_weights(close)
    w_fn = fn({"close": close})
    pd.testing.assert_frame_equal(w_class, w_fn)


# --------------------------------------------------------------------------- #
# signal warmup
# --------------------------------------------------------------------------- #
def test_weights_zero_before_z_warmup() -> None:
    """Bars before the z-score has enough history must have zero weight."""
    idx = pd.date_range("2005-01-01", periods=500, freq="B", tz="UTC")
    close = _sector_prices(n=len(idx))
    close.index = idx
    ts = _term_spread(idx)
    strat = YieldCurveSectorRotation(ts, z_window=1260, rebalance_days=1)
    w = strat.target_weights(close)
    # z-window 1260 not filled in 500 bars → all NaN → clipped NaN → 0
    assert (w.to_numpy() == 0.0).all()
