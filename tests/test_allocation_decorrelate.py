"""Tests-as-spec for the correlation-penalty allocation (EPIC B2).

De-correlation is the product: capital should tilt toward pods that genuinely diversify
the book and away from ones that merely mirror it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.allocation import PodRiskLimits, allocate, correlation_penalty

# non-triggering stop-outs so the test isolates the correlation tilt from the kill latch
_NO_KILL = PodRiskLimits(derisk_drawdown=0.5, kill_drawdown=0.9)


def _stream(mu: float, sigma: float, n: int = 1500, seed: int = 0) -> pd.Series:
    idx = pd.date_range("2014-01-01", periods=n, freq="B", tz="UTC")
    return pd.Series(np.random.default_rng(seed).normal(mu, sigma, n), index=idx)


def test_correlation_penalty_punishes_the_redundant_pod() -> None:
    a = _stream(0.0005, 0.01, seed=1)
    b = a + _stream(0.0, 0.0005, seed=9)  # ~a copy of a -> redundant
    c = _stream(0.0005, 0.01, seed=2)  # independent
    pen = correlation_penalty(pd.DataFrame({"a": a, "b": b, "c": c}), window=126).dropna()
    # the independent pod keeps more of its weight than the two redundant ones
    assert pen["c"].mean() > pen["a"].mean()
    assert pen["c"].mean() > pen["b"].mean()
    assert (pen <= 1.0 + 1e-9).all().all() and (pen >= -1e-9).all().all()


def test_correlation_penalty_is_causal() -> None:
    a, b = _stream(0.0005, 0.01, seed=1), _stream(0.0005, 0.01, seed=2)
    full = correlation_penalty(pd.DataFrame({"a": a, "b": b}), window=63)
    trunc = correlation_penalty(pd.DataFrame({"a": a.iloc[:800], "b": b.iloc[:800]}), window=63)
    shared = full.iloc[:800].dropna().index
    pd.testing.assert_frame_equal(full.loc[shared], trunc.loc[shared])


def test_decorrelate_tilts_capital_to_the_independent_pod() -> None:
    # p0 and p1 are nearly identical (redundant); p2 is independent; equal (high) quality so
    # trailing Sharpe stays positive and capital is actually allocated to tilt
    p0 = _stream(0.0015, 0.008, seed=1)
    p1 = p0 + _stream(0.0, 0.0004, seed=9)
    p2 = _stream(0.0015, 0.008, seed=2)
    pods = {"p0": p0, "p1": p1, "p2": p2}
    plain = allocate(pods, window=126, limits=_NO_KILL).weights.dropna().iloc[-200:].mean()
    deco = (
        allocate(pods, window=126, limits=_NO_KILL, decorrelate=True)
        .weights.dropna()
        .iloc[-200:]
        .mean()
    )
    # the penalty's effect is deterministic regardless of realized-Sharpe noise: the
    # independent pod gains share and the two redundant ones lose share versus no penalty
    assert deco["p2"] > plain["p2"]  # independent pod gains capital
    assert deco["p0"] < plain["p0"]  # redundant pod loses capital
    assert deco["p1"] < plain["p1"]  # redundant pod loses capital


def test_correlation_penalty_handles_a_zero_variance_peer() -> None:
    # a constant (zero-variance) pod makes its pairwise correlations NaN; the OTHER pods'
    # penalties must average over their *valid* peers only, not be diluted by the NaN term
    n, window = 300, 100
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(0)
    base = rng.normal(0, 0.01, n)
    a = base + rng.normal(0, 0.003, n)
    b = base + rng.normal(0, 0.003, n)  # correlated with a via the shared base
    df = pd.DataFrame({"a": a, "b": b, "flat": np.zeros(n)}, index=idx)
    pen = correlation_penalty(df, window=window)
    t = 250
    trailing = df.iloc[t - window : t]
    cab = abs(trailing["a"].corr(trailing["b"]))  # a's only valid peer correlation
    assert abs(pen.iloc[t]["a"] - (1.0 - cab)) < 1e-9  # uses the valid peer only, not /2
    assert np.isnan(pen.iloc[t]["flat"])  # an all-undefined pod -> NaN (dropped downstream)


def test_max_weight_cap_holds_when_a_zero_variance_pod_is_dropped() -> None:
    # decorrelate drops a zero-variance pod to a NaN weight; the per-pod cap must still bind on
    # the surviving pods, not be skipped because the row contains a NaN (a risk-control bypass)
    n = 400
    idx = pd.date_range("2014-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(1)
    pods = {
        "a": pd.Series(rng.normal(0.001, 0.01, n), index=idx),
        "b": pd.Series(rng.normal(0.001, 0.01, n), index=idx),
        "flat": pd.Series(0.0, index=idx),  # zero-variance -> NaN correlation penalty -> dropped
    }
    res = allocate(pods, window=60, limits=_NO_KILL, decorrelate=True, max_weight=0.5)
    mx = res.weights.max(axis=1).dropna()  # max over the surviving pods per row
    assert (mx <= 0.5 + 1e-9).all()  # the cap binds even on the partial-NaN rows


def test_decorrelate_off_is_unchanged_default() -> None:
    pods = {"a": _stream(0.0006, 0.01, seed=1), "b": _stream(0.0006, 0.01, seed=2)}
    a = allocate(pods, window=126).weights
    b = allocate(pods, window=126, decorrelate=False).weights
    pd.testing.assert_frame_equal(a, b)
