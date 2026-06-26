"""Unit tests for the VRP factor + VRPTiming strategy.

Test contract (per CLAUDE.md):
  - dtype/shape/UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: signal at bar t never depends on close[t+1] or vix_close[t+1]
  - against hand-constructed inputs, the factor numbers match the textbook
    formula (annualised IV - annualised RV) and the strategy state machine
    flips long/flat at the correct z-score thresholds.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.vrp import ImpliedVariance, RealizedVariance, VRPFactor, vrp_zscore
from quant.strategy.vrp_timing import VRPTiming


def _bars(close: np.ndarray, vix: np.ndarray | None = None) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    df = pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)
    if vix is not None:
        df["vix_close"] = vix.astype(float)
    return df


# ---------------------------- Realized variance ----------------------------


def test_realized_variance_matches_textbook_formula() -> None:
    rng = np.random.default_rng(0)
    close = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, 100)))
    rv = RealizedVariance(window=21).compute(_bars(close))
    # Recompute with the same convention and check the last value.
    r = pd.Series(close).pct_change()
    expected_last = float((r * r).rolling(21).mean().iloc[-1]) * 252.0
    assert rv.iloc[-1] == pytest.approx(expected_last, rel=1e-12, abs=1e-12)


def test_realized_variance_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        RealizedVariance(window=1)
    with pytest.raises(ValueError):
        RealizedVariance(periods_per_year=0)


def test_realized_variance_on_flat_series_is_zero_after_warmup() -> None:
    rv = RealizedVariance(window=21).compute(_bars(np.full(60, 100.0)))
    # First 21 values NaN (window not full + needs pct_change), rest 0.0.
    assert rv.iloc[-1] == pytest.approx(0.0, abs=1e-18)
    assert rv.iloc[:21].isna().all()


# --------------------------- Implied variance -----------------------------


def test_implied_variance_matches_textbook_formula() -> None:
    vix = np.array([10.0, 20.0, 30.0, 40.0])
    iv = ImpliedVariance().compute(_bars(np.full(4, 100.0), vix))
    expected = (vix / 100.0) ** 2
    np.testing.assert_allclose(iv.to_numpy(), expected, rtol=1e-12)


def test_implied_variance_requires_vix_column() -> None:
    with pytest.raises(KeyError):
        ImpliedVariance().compute(_bars(np.full(10, 100.0)))


# ----------------------------- VRP factor --------------------------------


def test_vrpfactor_iv_minus_rv_identity() -> None:
    """VRP = IV - RV at every non-NaN bar (smoothing=1 disables MA)."""
    rng = np.random.default_rng(1)
    close = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, 200)))
    vix = 15.0 + rng.normal(0, 2.0, 200)
    bars = _bars(close, vix)
    vrp = VRPFactor(rv_window=21, smoothing=1).compute(bars)
    rv = RealizedVariance(window=21).compute(bars)
    iv = ImpliedVariance().compute(bars)
    diff = vrp.dropna() - (iv - rv).dropna()
    assert diff.abs().max() < 1e-12


def test_vrpfactor_requires_vix_column() -> None:
    f = VRPFactor()
    with pytest.raises(KeyError):
        f.compute(_bars(np.full(50, 100.0)))


def test_vrpfactor_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        VRPFactor(rv_window=1)
    with pytest.raises(ValueError):
        VRPFactor(smoothing=0)


def test_vrpfactor_truncation_invariance() -> None:
    """Critical lookahead test: VRP at bar t computed on bars[:t+1] must
    equal VRP at bar t computed on the full series. If the implementation
    used a centred window or peeked at future returns, this would fail.
    """
    rng = np.random.default_rng(2)
    close = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.012, 400)))
    vix = 18.0 + 3.0 * rng.normal(0, 1.0, 400)
    bars = _bars(close, vix)
    f = VRPFactor(rv_window=21, smoothing=5)
    full = f.compute(bars)
    # Probe a handful of cut points well past the warmup.
    for t in (50, 100, 200, 350):
        partial = f.compute(bars.iloc[: t + 1]).iloc[-1]
        assert partial == pytest.approx(full.iloc[t], rel=1e-12, abs=1e-12)


def test_vrpfactor_smoothing_increases_warmup_length() -> None:
    rng = np.random.default_rng(3)
    close = 100.0 + rng.normal(0, 1.0, 80)
    vix = 20.0 + rng.normal(0, 1.0, 80)
    bars = _bars(close, vix)
    f1 = VRPFactor(rv_window=21, smoothing=1).compute(bars)
    f5 = VRPFactor(rv_window=21, smoothing=5).compute(bars)
    # Smoothing of 5 should add exactly 4 more leading NaNs than smoothing=1.
    assert int(f1.isna().sum()) + 4 == int(f5.isna().sum())


# ------------------------------ z-score ----------------------------------


def test_vrp_zscore_known_value() -> None:
    s = pd.Series(np.arange(100.0))
    z = vrp_zscore(s, window=10)
    # Last 10 values: arange(90, 100), mean=94.5, std (ddof=0) = sqrt((1/10)*sum((x-94.5)^2))
    window_vals = np.arange(90.0, 100.0)
    mu = window_vals.mean()
    sd = window_vals.std(ddof=0)
    expected = (window_vals[-1] - mu) / sd
    assert z.iloc[-1] == pytest.approx(expected, rel=1e-12)


def test_vrp_zscore_rejects_short_window() -> None:
    with pytest.raises(ValueError):
        vrp_zscore(pd.Series([1.0, 2.0]), window=5)


# ----------------------------- Strategy ----------------------------------


def test_vrp_timing_rejects_inverted_thresholds() -> None:
    with pytest.raises(ValueError):
        VRPTiming(long_threshold=-1.0, flat_threshold=0.0)
    with pytest.raises(ValueError):
        VRPTiming(long_threshold=0.5, flat_threshold=0.5)  # band closed


def test_vrp_timing_requires_vix_column() -> None:
    strat = VRPTiming()
    with pytest.raises(KeyError):
        strat.signals(_bars(np.full(400, 100.0)))


def test_vrp_timing_no_signal_on_flat_inputs() -> None:
    """Flat close + flat VIX → IV - RV is a constant, z-score is undefined
    (zero std) → no entries / exits are emitted."""
    strat = VRPTiming(zscore_window=60)
    sig = strat.signals(_bars(np.full(400, 100.0), np.full(400, 20.0)))
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()


def test_vrp_timing_emits_long_when_vrp_spikes() -> None:
    """Build a controlled tape: low VIX baseline + a sustained VIX uplift.
    A sustained jump in VIX with flat realised vol pushes VRP above the
    long threshold, and the strategy should emit at least one entry."""
    n = 400
    close = np.full(n, 100.0) + np.random.default_rng(4).normal(0, 0.05, n)
    vix = np.full(n, 12.0)
    vix[300:] = 30.0  # sustained insurance-rich regime in the tail
    strat = VRPTiming(
        rv_window=21, smoothing=5, zscore_window=120, long_threshold=0.5, flat_threshold=-0.5
    )
    sig = strat.signals(_bars(close, vix))
    assert sig.long_entries.any(), "expected an entry in the high-VRP tail"


def test_vrp_timing_truncation_invariance() -> None:
    """Strategy signal at bar t computed on bars[:t+1] must equal the
    signal at bar t computed on the full series. This is the canonical
    look-ahead reversal test."""
    rng = np.random.default_rng(5)
    close = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.012, 600)))
    vix = 18.0 + 3.0 * rng.normal(0, 1.0, 600)
    bars = _bars(close, vix)
    strat = VRPTiming(rv_window=21, smoothing=5, zscore_window=200)
    full = strat.signals(bars)
    for t in (300, 400, 500):
        partial = strat.signals(bars.iloc[: t + 1])
        assert bool(partial.long_entries.iloc[t]) == bool(full.long_entries.iloc[t])
        assert bool(partial.long_exits.iloc[t]) == bool(full.long_exits.iloc[t])


def test_vrp_timing_short_input_does_not_crash() -> None:
    strat = VRPTiming(zscore_window=252)
    sig = strat.signals(_bars(np.full(10, 100.0), np.full(10, 15.0)))
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()
    assert len(sig.long_entries) == 10


def test_vrp_timing_returns_bool_series() -> None:
    rng = np.random.default_rng(6)
    close = 100.0 + rng.normal(0, 1.0, 300)
    vix = 20.0 + rng.normal(0, 2.0, 300)
    strat = VRPTiming(zscore_window=100)
    sig = strat.signals(_bars(close, vix))
    assert sig.long_entries.dtype == np.dtype(bool)
    assert sig.long_exits.dtype == np.dtype(bool)
    assert len(sig.long_entries) == 300
    assert len(sig.long_exits) == 300
