"""Tests for the conditional bond-duration signal (yield-curve slope + level guardrail).

The signal is macro-derived (from UST10Y / UST3M level series), not from the tradeable
ETF's own bars — it lives at the boundary between the ``quant.macro`` primitives and
the tradeable ETF universe. Behavior we pin here:

1.  ``slope_zscore`` is a rolling z-score of the term spread, clipped to ``[-1, +1]``.
2.  The signal is **strictly causal** — truncating the input series must not change any
    value at a shared date (the truncation-invariance property the harness gate checks).
3.  ``duration_signal`` broadcasts one macro-derived scalar per date across all names
    (basket-weighted) so no single ETF drives the headline number.
4.  The optional ``yield_level_floor`` gate zeros positive weights when the long yield
    is below its trailing percentile — this is what would have kept a naive slope trade
    out of the 2020-2021 all-time-low-yield trap.
5.  The signal is real-valued and finite even under NaN / short-history inputs.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.bond_slope import duration_signal, slope_zscore


def _series(vals: list[float], start: str = "2010-01-01") -> pd.Series:
    idx = pd.date_range(start, periods=len(vals), freq="B", tz="UTC")
    return pd.Series(vals, index=idx, dtype=float)


def test_slope_zscore_shape_and_dtype() -> None:
    long = _series([4.0] * 400)
    short = _series([2.0] * 400)
    z = slope_zscore(long, short, lookback_days=252)
    assert isinstance(z, pd.Series)
    assert z.dtype == float
    assert len(z) == 400
    # constant spread -> zero-std window -> NaN (not a crash)
    assert z.iloc[-1] != z.iloc[-1] or z.iloc[-1] == 0.0  # NaN or 0 acceptable


def test_slope_zscore_positive_when_spread_widens() -> None:
    # 500-day baseline at 1.0, then jump to 3.0 for the last 20 days
    long_vals = [4.0] * 500 + [6.0] * 20
    short_vals = [3.0] * 500 + [3.0] * 20
    long = _series(long_vals)
    short = _series(short_vals)
    z = slope_zscore(long, short, lookback_days=252)
    # after the widening, z-score should be strongly positive (clipped to +1)
    assert z.iloc[-1] == 1.0


def test_slope_zscore_negative_when_spread_inverts() -> None:
    long_vals = [4.0] * 500 + [1.0] * 20
    short_vals = [3.0] * 500 + [3.0] * 20
    long = _series(long_vals)
    short = _series(short_vals)
    z = slope_zscore(long, short, lookback_days=252)
    # spread went from +1 to -2, z-score strongly negative -> clip to -1
    assert z.iloc[-1] == -1.0


def test_slope_zscore_clipped_to_unit_range() -> None:
    rng = np.random.default_rng(0)
    long_v = 4.0 + rng.normal(0, 0.3, 1000)
    short_v = 2.0 + rng.normal(0, 0.1, 1000)
    long_v[-50:] += 5.0  # extreme widening
    z = slope_zscore(_series(list(long_v)), _series(list(short_v)), lookback_days=252)
    finite = z.dropna()
    assert (finite >= -1.0 - 1e-12).all() and (finite <= 1.0 + 1e-12).all()


def test_slope_zscore_truncation_invariance() -> None:
    """Truncating the tail must leave shared-date values unchanged (causality)."""
    rng = np.random.default_rng(1)
    long_v = 4.0 + rng.normal(0, 0.3, 800).cumsum() / 40.0
    short_v = 2.0 + rng.normal(0, 0.2, 800).cumsum() / 40.0
    long = _series(list(long_v))
    short = _series(list(short_v))
    full = slope_zscore(long, short, lookback_days=252)
    trunc = slope_zscore(long.iloc[:500], short.iloc[:500], lookback_days=252)
    # shared dates must match — the tail cannot rewrite the past
    pd.testing.assert_series_equal(full.iloc[:500], trunc, check_names=False)


def test_duration_signal_broadcasts_across_names() -> None:
    long = _series([4.0] * 400 + [6.0] * 20)
    short = _series([2.0] * 420)
    # tradeable names: TLT, IEF
    close = pd.DataFrame(
        {"TLT": [100.0] * 420, "IEF": [110.0] * 420},
        index=long.index,
    )
    w = duration_signal(close, long_yield=long, short_yield=short, lookback_days=252)
    # same value per date across names — basket, not single-name cherry pick
    assert (w["TLT"] == w["IEF"]).all()
    # after widening, weight is positive (long duration)
    assert w["TLT"].iloc[-1] > 0.0


def test_duration_signal_columns_match_close_panel() -> None:
    long = _series([4.0] * 300)
    short = _series([2.0] * 300)
    close = pd.DataFrame(
        {"TLT": [100.0] * 300, "IEF": [110.0] * 300, "SHY": [80.0] * 300},
        index=long.index,
    )
    w = duration_signal(close, long_yield=long, short_yield=short, lookback_days=200)
    assert list(w.columns) == list(close.columns)
    assert w.index.equals(close.index)


def test_duration_signal_yield_level_floor_kills_positive_when_yields_low() -> None:
    # 500 days of "normal" yields, then the long yield collapses while the spread widens.
    # Setup engineered so that at the tail: (a) slope z-score is strongly positive
    # (curve steeper than history), (b) the long yield sits at its trailing low.
    long_normal = [5.0] * 500
    short_normal = [3.0] * 500
    long_low = [2.0] * 20  # long yield dropped 3pp
    short_low = [-1.0] * 20  # short yield dropped 4pp -> spread went 2.0 -> 3.0 (widened)
    long = _series(long_normal + long_low)
    short = _series(short_normal + short_low)
    close = pd.DataFrame({"TLT": [100.0] * 520, "IEF": [110.0] * 520}, index=long.index)
    # Sanity: without the gate, the widened spread should force a POSITIVE weight at the tail
    w_ungated = duration_signal(close, long_yield=long, short_yield=short, lookback_days=252)
    assert w_ungated["TLT"].iloc[-1] > 0.0

    # With the level gate (percentile=0.5, ~median), the long yield of 2.0 is below the
    # trailing median (~5.0) -> the positive weight is gated to 0.
    w_gated = duration_signal(
        close,
        long_yield=long,
        short_yield=short,
        lookback_days=252,
        yield_level_lookback_days=252,
        yield_level_percentile=0.5,
    )
    assert w_gated["TLT"].iloc[-1] == 0.0


def test_duration_signal_handles_nan_inputs_gracefully() -> None:
    long = _series([4.0] * 100 + [float("nan")] * 20 + [4.0] * 200)
    short = _series([2.0] * 320)
    close = pd.DataFrame({"TLT": [100.0] * 320, "IEF": [110.0] * 320}, index=long.index)
    w = duration_signal(close, long_yield=long, short_yield=short, lookback_days=100)
    # no crashes, finite (or NaN) values only, no infinities
    assert not np.isinf(w.to_numpy()).any()


def test_slope_zscore_short_history_returns_nan_not_crash() -> None:
    long = _series([4.0] * 30)
    short = _series([2.0] * 30)
    z = slope_zscore(long, short, lookback_days=252)
    assert len(z) == 30
    # not enough history for the rolling window -> all NaN, no crash
    assert z.isna().all()


def test_slope_zscore_uses_only_past_data() -> None:
    """A z-score value at time t must depend only on data up to (and including) t.

    Concretely: rewriting data AFTER t must not change the value AT t.
    """
    rng = np.random.default_rng(42)
    long = _series(list(4.0 + rng.normal(0, 0.3, 500)))
    short = _series(list(2.0 + rng.normal(0, 0.1, 500)))
    z_orig = slope_zscore(long, short, lookback_days=252)
    # corrupt the tail
    long_corrupt = long.copy()
    long_corrupt.iloc[300:] = 100.0
    short_corrupt = short.copy()
    short_corrupt.iloc[300:] = -100.0
    z_corrupt = slope_zscore(long_corrupt, short_corrupt, lookback_days=252)
    # values at t=250 (well before the corruption) must be identical
    assert z_orig.iloc[250] == z_corrupt.iloc[250] or (
        pd.isna(z_orig.iloc[250]) and pd.isna(z_corrupt.iloc[250])
    )


def test_duration_signal_empty_close_panel_returns_empty() -> None:
    long = _series([4.0] * 300)
    short = _series([2.0] * 300)
    empty_close = pd.DataFrame(index=long.index)
    w = duration_signal(empty_close, long_yield=long, short_yield=short, lookback_days=100)
    assert w.empty or w.shape[1] == 0


def test_duration_signal_is_causal_truncation_invariant() -> None:
    """The returned weight at date t must depend only on data up to (and including) t.

    Concretely: the signal computed on the full series and on the same series
    truncated at some later date must agree on every shared date. Downstream the
    engine shifts by one bar to convert this "known at t" signal into an
    executable position at t+1 — this test proves the shift is safe.
    """
    rng = np.random.default_rng(7)
    long = _series(list(4.0 + rng.normal(0, 0.2, 500).cumsum() / 30.0))
    short = _series(list(2.0 + rng.normal(0, 0.1, 500).cumsum() / 30.0))
    close = pd.DataFrame({"TLT": [100.0] * 500, "IEF": [110.0] * 500}, index=long.index)
    w_full = duration_signal(close, long_yield=long, short_yield=short, lookback_days=252)
    # truncate — the harness's truncation gate does exactly this
    w_trunc = duration_signal(
        close.iloc[:400],
        long_yield=long.iloc[:400],
        short_yield=short.iloc[:400],
        lookback_days=252,
    )
    pd.testing.assert_frame_equal(w_full.iloc[:400], w_trunc, check_names=False, check_freq=False)
