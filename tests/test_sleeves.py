from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.sleeves import (
    combine_sleeves,
    correlation_matrix,
    diversification_report,
)


def _sleeve(mu: float, sigma: float, n: int = 2520, seed: int = 0) -> pd.Series:
    idx = pd.date_range("2015-01-01", periods=n, freq="B", tz="UTC")
    return pd.Series(np.random.default_rng(seed).normal(mu, sigma, n), index=idx)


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
