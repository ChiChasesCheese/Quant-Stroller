"""Sentiment factorization: normalization bounds, composite range, causality.

Formerly ``quant.sentiment.indicators`` — merged into :mod:`quant.macro.indicators`
in qs-6yyk.13 (0 src importers, sole factorization layer over ``quant.data.sentiment``,
mirrors the macro module's causal discipline)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.macro.indicators import (
    composite_index,
    contrarian_signal,
    fear_greed_from_macro,
    rolling_percentile,
    rolling_z,
)


def _dates(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")


def test_rolling_percentile_bounds_and_orientation() -> None:
    s = pd.Series(np.arange(100.0), index=_dates(100))
    pct = rolling_percentile(s, window=20)
    valid = pct.dropna()
    assert valid.min() >= 0.0 and valid.max() <= 100.0
    # A monotonically rising series is always at the top of its trailing window.
    assert valid.iloc[-1] == 100.0


def test_rolling_z_leading_window_is_nan() -> None:
    s = pd.Series(np.arange(300.0), index=_dates(300))
    z = rolling_z(s, window=252)
    assert z.iloc[:100].isna().all()  # not enough history (< window//2)
    assert z.iloc[-1] == z.iloc[-1]  # not NaN once warmed


def test_composite_index_in_range_and_partial_panel() -> None:
    idx = _dates(300)
    df = pd.DataFrame(
        {
            "a": np.linspace(0, 1, 300),
            "b": np.sin(np.linspace(0, 10, 300)),
        },
        index=idx,
    )
    comp = composite_index(df, window=60).dropna()
    assert comp.min() >= 0.0 and comp.max() <= 100.0
    # Dropping a column still yields a score (skipna across available columns).
    df2 = df.copy()
    df2.loc[df2.index[-1], "b"] = np.nan
    assert not np.isnan(composite_index(df2, window=60).iloc[-1])


def test_fear_greed_from_macro_reads_greed_vs_fear() -> None:
    idx = _dates(400)
    t = np.linspace(0.0, 1.0, 400)
    # Accelerating rally (convex-up SPX, collapsing VIX, HY outperforming) = greed.
    greedy = pd.DataFrame(
        {
            "SPX": 100.0 + 100.0 * t**2,
            "VIX": 35.0 - 20.0 * t**2,
            "HYG": 80.0 + 15.0 * t**2,
            "LQD": np.full(400, 110.0),
        },
        index=idx,
    )
    # Mirror image (accelerating selloff, VIX spiking, HY underperforming) = fear.
    fearful = pd.DataFrame(
        {
            "SPX": 200.0 - 100.0 * t**2,
            "VIX": 15.0 + 20.0 * t**2,
            "HYG": 95.0 - 15.0 * t**2,
            "LQD": np.full(400, 110.0),
        },
        index=idx,
    )
    g = fear_greed_from_macro(greedy, window=126).dropna()
    f = fear_greed_from_macro(fearful, window=126).dropna()
    assert g.min() >= 0.0 and g.max() <= 100.0
    assert g.iloc[-1] > 70.0  # tail of an accelerating rally reads greedy
    assert f.iloc[-1] < 30.0  # tail of an accelerating selloff reads fearful
    # No usable columns -> all-NaN series (no score, no crash).
    assert fear_greed_from_macro(pd.DataFrame(index=idx)).isna().all()


def test_contrarian_signal_is_causal_and_fades_extremes() -> None:
    # Middle then a jump to extreme fear on the last day.
    idx = _dates(6)
    index = pd.Series([50, 50, 50, 50, 50, 10], index=idx, dtype="float64")
    sig = contrarian_signal(index, fear_below=25, greed_above=75)
    # First bar has no prior -> NaN (can't act without lag).
    assert np.isnan(sig.iloc[0])
    # The extreme prints at t=5 but is only *knowable* at t=6; within this window
    # every acted bar still sees a lagged value of 50 -> no position taken.
    assert (sig.iloc[1:] == 0.0).all()

    # Extreme greed one bar earlier -> signal appears the NEXT bar (lagged), short.
    index2 = pd.Series([50, 90, 50, 50], index=_dates(4), dtype="float64")
    sig2 = contrarian_signal(index2, fear_below=25, greed_above=75)
    assert sig2.iloc[2] == -1.0  # reacts to the t=1 greed spike at t=2
    assert sig2.iloc[1] == 0.0  # does not peek at its own bar


def test_composite_index_empty_columns_returns_all_nan() -> None:
    # Zero-column frame -> float64 series aligned to the index, no score (no crash).
    idx = _dates(5)
    out = composite_index(pd.DataFrame(index=idx), window=3)
    assert out.isna().all()
    assert list(out.index) == list(idx)
    assert out.dtype == np.dtype("float64")


def test_contrarian_signal_fear_extreme_is_long_next_bar() -> None:
    # Extreme fear one bar earlier -> signal appears the NEXT bar (lagged), long.
    index = pd.Series([50, 10, 50, 50], index=_dates(4), dtype="float64")
    sig = contrarian_signal(index, fear_below=25, greed_above=75)
    assert sig.iloc[2] == 1.0  # reacts to the t=1 fear spike at t=2
    assert sig.iloc[1] == 0.0  # does not peek at its own bar


def test_fear_greed_from_macro_vix_only_still_scores() -> None:
    # Partial panel: only VIX -> low_vol leg still yields a composite (no crash).
    idx = _dates(200)
    calm = pd.DataFrame({"VIX": np.linspace(40.0, 12.0, 200)}, index=idx)
    spike = pd.DataFrame({"VIX": np.linspace(12.0, 40.0, 200)}, index=idx)
    g = fear_greed_from_macro(calm, window=60).dropna()
    f = fear_greed_from_macro(spike, window=60).dropna()
    assert not g.empty and not f.empty
    assert g.min() >= 0.0 and g.max() <= 100.0
    # Falling VIX (calm) reads greedier than rising VIX (fear) at the tail.
    assert g.iloc[-1] > f.iloc[-1]
