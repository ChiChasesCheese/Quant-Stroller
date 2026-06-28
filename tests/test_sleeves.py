from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.sleeves import (
    combine_sleeves,
    correlation_matrix,
    diversification_report,
    stress_correlation,
)


def _sleeve(mu: float, sigma: float, n: int = 2520, seed: int = 0) -> pd.Series:
    idx = pd.date_range("2015-01-01", periods=n, freq="B", tz="UTC")
    return pd.Series(np.random.default_rng(seed).normal(mu, sigma, n), index=idx)


def test_stress_correlation_detects_breakdown() -> None:
    # a sleeve that is independent in calm but tanks WITH the benchmark on its worst days
    rng = np.random.default_rng(7)
    n = 4000
    idx = pd.date_range("2010-01-01", periods=n, freq="B", tz="UTC")
    bench = pd.Series(rng.normal(0, 0.01, n), index=idx)
    crash = bench <= bench.quantile(0.05)
    a = pd.Series(rng.normal(0, 0.01, n), index=idx)
    a[crash] = bench[crash] * 0.8 + rng.normal(0, 0.002, crash.sum())  # correlated only in stress
    rep = stress_correlation({"bench": bench, "a": a}, benchmark="bench", q=0.05)
    assert rep["calm_mean_corr"] < 0.15  # ~uncorrelated normally
    assert rep["stress_mean_corr"] > 0.5  # but together in the crash
    assert rep["breakdown"] > 0.4  # diversification degrades in stress


def test_stress_correlation_no_breakdown_for_independent() -> None:
    rng = np.random.default_rng(8)
    n = 4000
    idx = pd.date_range("2010-01-01", periods=n, freq="B", tz="UTC")
    bench = pd.Series(rng.normal(0, 0.01, n), index=idx)
    a = pd.Series(rng.normal(0, 0.01, n), index=idx)  # genuinely independent
    rep = stress_correlation({"bench": bench, "a": a}, benchmark="bench", q=0.05)
    assert abs(rep["breakdown"]) < 0.2  # no meaningful breakdown


def test_correlation_matrix_of_independent_sleeves_is_near_identity() -> None:
    rets = {"a": _sleeve(0.0003, 0.01, seed=1), "b": _sleeve(0.0003, 0.01, seed=2)}
    c = correlation_matrix(rets)
    assert abs(c.loc["a", "b"]) < 0.1  # independent → ~0 off-diagonal
    assert c.loc["a", "a"] == 1.0


def test_combining_two_uncorrelated_equal_sleeves_lifts_sharpe_by_sqrt2() -> None:
    # high signal-to-noise + lots of data so the √2 diversification holds tightly (it is an
    # expectation; at low Sharpe finite-sample noise dominates)
    a = _sleeve(0.002, 0.008, n=5040, seed=1)
    b = _sleeve(0.002, 0.008, n=5040, seed=2)  # same mean/vol, independent
    combined = combine_sleeves({"a": a, "b": b}, scheme="equal")
    s_single = a.mean() / a.std() * np.sqrt(252)
    s_combined = combined.mean() / combined.std() * np.sqrt(252)
    # uncorrelated diversification: combined Sharpe ≈ single x sqrt(2) (~1.41)
    assert 1.25 < s_combined / s_single < 1.55


def test_combine_window_weights_are_causal() -> None:
    # rolling-window inverse-vol weights must use only past data (no full-sample lookahead)
    a = _sleeve(0.0003, 0.01, n=600, seed=1)
    b = _sleeve(0.0003, 0.02, n=600, seed=2)
    full = combine_sleeves({"a": a, "b": b}, scheme="inverse_vol", window=63)
    trunc = combine_sleeves({"a": a.iloc[:400], "b": b.iloc[:400]}, scheme="inverse_vol", window=63)
    shared = full.iloc[:400].dropna()
    pd.testing.assert_series_equal(full.loc[shared.index], trunc.loc[shared.index])


def test_combine_window_none_is_static_full_sample() -> None:
    a = _sleeve(0.0004, 0.01, seed=1)
    b = _sleeve(0.0004, 0.01, seed=2)
    # window=None keeps the original static-weight behavior (unchanged)
    static = combine_sleeves({"a": a, "b": b}, scheme="equal")
    assert combine_sleeves({"a": a, "b": b}, scheme="equal", window=None).equals(static)


def test_inverse_vol_downweights_the_noisier_sleeve() -> None:
    calm = _sleeve(0.0003, 0.005, seed=1)
    wild = _sleeve(0.0003, 0.02, seed=2)  # 4x the vol
    # under inverse-vol the calm sleeve dominates → combined vol closer to calm's
    combined = combine_sleeves({"calm": calm, "wild": wild}, scheme="inverse_vol")
    assert combined.std() < (calm.std() + wild.std()) / 2  # not a naive average


def test_diversification_report_beats_best_single() -> None:
    rets = {
        "a": _sleeve(0.002, 0.008, n=5040, seed=1),
        "b": _sleeve(0.002, 0.008, n=5040, seed=2),
        "c": _sleeve(0.002, 0.008, n=5040, seed=3),
    }
    rep = diversification_report(rets)
    assert set(rep) >= {"per_sleeve_sharpe", "mean_correlation", "combined_sharpe", "div_ratio"}
    assert rep["combined_sharpe"] > max(rep["per_sleeve_sharpe"].values())  # diversification helps
    assert rep["div_ratio"] > 1.0
