"""Unit tests for the VIX term-structure timing overlay.

Coverage:
- basic contango-vs-backwardation split
- smoothing damps a single-day spike
- NaN in the ratio (warm-up / missing far leg) resolves to flat, not long
- lookahead invariance: a future ratio value cannot change any earlier weight
- basket broadcast produces identical columns
- config sanity (bad smooth raises)
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.vol_term_timing import (
    VolTermStructureSignal,
    timing_weights,
    vix_ratio,
)


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")


def test_signal_flags_contango_only() -> None:
    idx = _idx(4)
    ratios = pd.Series([1.10, 0.95, 1.02, 0.80], index=idx)
    bars = pd.DataFrame({"vix_ratio": ratios}, index=idx)
    flag = VolTermStructureSignal(threshold=1.0).compute(bars)
    assert flag.tolist() == [1.0, 0.0, 1.0, 0.0]


def test_signal_missing_ratio_is_flat_not_long() -> None:
    idx = _idx(3)
    ratios = pd.Series([np.nan, 1.20, np.nan], index=idx)
    bars = pd.DataFrame({"vix_ratio": ratios}, index=idx)
    flag = VolTermStructureSignal(threshold=1.0).compute(bars)
    # NaN must never resolve to long — a warm-up bar with no ratio is cash.
    assert flag.tolist() == [0.0, 1.0, 0.0]


def test_smoothing_damps_one_day_backwardation_spike() -> None:
    idx = _idx(5)
    # A brief drop below 1.0 in the middle; a 3-bar smoother should keep the
    # rolling average above 1.0 and stay long instead of flipping to cash.
    ratios = pd.Series([1.15, 1.10, 0.90, 1.10, 1.12], index=idx)
    bars = pd.DataFrame({"vix_ratio": ratios}, index=idx)
    raw = VolTermStructureSignal(threshold=1.0, smooth=1).compute(bars)
    smoothed = VolTermStructureSignal(threshold=1.0, smooth=3).compute(bars)
    assert raw.tolist() == [1.0, 1.0, 0.0, 1.0, 1.0]  # single-day flip in raw
    assert smoothed.iloc[2] == 1.0  # smoother holds through the spike


def test_signal_causal_no_lookahead() -> None:
    """Changing the last ratio value cannot alter any earlier weight."""
    idx = _idx(60)
    rng = np.random.default_rng(0)
    ratios = pd.Series(rng.normal(1.05, 0.05, 60), index=idx)
    bars = pd.DataFrame({"vix_ratio": ratios}, index=idx)
    sig = VolTermStructureSignal(threshold=1.0, smooth=5)
    base = sig.compute(bars)

    poisoned = ratios.copy()
    poisoned.iloc[-1] = -99.0  # perturb the last bar only
    bars_p = pd.DataFrame({"vix_ratio": poisoned}, index=idx)
    perturbed = sig.compute(bars_p)

    pd.testing.assert_series_equal(base.iloc[:-1], perturbed.iloc[:-1])


def test_bad_smooth_raises() -> None:
    with pytest.raises(ValueError):
        VolTermStructureSignal(threshold=1.0, smooth=0)
    with pytest.raises(ValueError):
        timing_weights(pd.Series([1.0]), ["A"], smooth=-1)


def test_missing_ratio_column_raises() -> None:
    bars = pd.DataFrame({"close": [1.0, 2.0]}, index=_idx(2))
    with pytest.raises(KeyError):
        VolTermStructureSignal().compute(bars)


def test_vix_ratio_matches_far_over_near() -> None:
    idx = _idx(2)
    vix = pd.Series([20.0, 40.0], index=idx)  # near
    vix3m = pd.Series([22.0, 30.0], index=idx)  # far
    r = vix_ratio(vix, vix3m)
    assert r.iloc[0] == pytest.approx(1.10)  # contango
    assert r.iloc[1] == pytest.approx(0.75)  # backwardation


def test_timing_weights_broadcasts_uniformly() -> None:
    idx = _idx(4)
    ratios = pd.Series([1.20, 0.90, 1.10, np.nan], index=idx)
    w = timing_weights(ratios, ["SPY", "QQQ", "IWM"])  # gross=1 default -> 1/N per asset
    # each column is the flag series scaled by 1/N (dollar-neutral basket, not 3x levered)
    expected = [1.0 / 3.0, 0.0, 1.0 / 3.0, 0.0]
    for col in ("SPY", "QQQ", "IWM"):
        assert w[col].round(6).tolist() == pytest.approx(expected)
    # rowwise gross exposure on a long bar is 1.0, not len(columns)
    long_bar = w.iloc[0].sum()
    assert long_bar == pytest.approx(1.0)
    # NaN warm-up bar is cash, not long
    assert (w.iloc[-1] == 0.0).all()


def test_timing_weights_gross_scaling() -> None:
    """Passing gross=0.5 halves each column; gross=2 doubles it (explicit leverage)."""
    idx = _idx(1)
    r = pd.Series([1.2], index=idx)
    w_half = timing_weights(r, ["A", "B"], gross=0.5)
    w_full = timing_weights(r, ["A", "B"], gross=1.0)
    w_double = timing_weights(r, ["A", "B"], gross=2.0)
    assert w_half.iloc[0].sum() == pytest.approx(0.5)
    assert w_full.iloc[0].sum() == pytest.approx(1.0)
    assert w_double.iloc[0].sum() == pytest.approx(2.0)


def test_timing_weights_empty_columns_raise() -> None:
    with pytest.raises(ValueError):
        timing_weights(pd.Series([1.0]), [])


def test_empty_input_produces_empty_signal() -> None:
    empty = pd.DataFrame({"vix_ratio": pd.Series(dtype=float)})
    out = VolTermStructureSignal().compute(empty)
    assert out.empty
