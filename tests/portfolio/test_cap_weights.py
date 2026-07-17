"""Tests-as-spec for bounded weights (cap_weights) + the per-pod concentration cap.

Kakushadze's 'combining alphas via bounded regression' bounds each alpha's weight so one
doesn't own the blend; Citadel caps single-pod/single-name concentration. cap_weights is
that primitive — enforce a per-name cap, redistribute the excess, preserve the total.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.allocation import PodRiskLimits, allocate, gross_exposure
from quant.portfolio.construction import cap_weights


def test_cap_weights_caps_and_preserves_total() -> None:
    w = pd.Series({"a": 0.7, "b": 0.2, "c": 0.1})
    capped = cap_weights(w, bound=0.5)
    assert capped.max() <= 0.5 + 1e-9  # the dominant name is capped
    assert abs(capped.sum() - 1.0) < 1e-9  # total preserved


def test_cap_weights_redistributes_to_zero_weight_names() -> None:
    w = pd.Series({"a": 1.0, "b": 0.0, "c": 0.0})
    capped = cap_weights(w, bound=0.5)
    # the excess is spread to the empty names, not lost
    assert abs(capped["a"] - 0.5) < 1e-9
    assert abs(capped["b"] - 0.25) < 1e-9
    assert abs(capped["c"] - 0.25) < 1e-9


def test_cap_weights_leaves_an_already_bounded_vector_unchanged() -> None:
    w = pd.Series({"a": 0.3, "b": 0.3, "c": 0.4})
    pd.testing.assert_series_equal(cap_weights(w, bound=0.5), w)


def test_cap_weights_infeasible_bound_falls_back_to_equal() -> None:
    # bound * n < total -> impossible to keep all <= bound; closest feasible is equal
    w = pd.Series({"a": 0.7, "b": 0.3})
    capped = cap_weights(w, bound=0.3)
    assert abs(capped["a"] - 0.5) < 1e-9 and abs(capped["b"] - 0.5) < 1e-9


def _stream(mu: float, sigma: float, n: int, seed: int) -> pd.Series:
    idx = pd.date_range("2012-01-01", periods=n, freq="B", tz="UTC")
    return pd.Series(np.random.default_rng(seed).normal(mu, sigma, n), index=idx)


def test_allocate_max_weight_caps_per_pod_concentration() -> None:
    # one pod is far stronger and would otherwise dominate the book
    pods = {
        "star": _stream(0.0030, 0.008, n=1200, seed=1),
        "b": _stream(0.0004, 0.010, n=1200, seed=2),
        "c": _stream(0.0004, 0.010, n=1200, seed=3),
    }
    nk = PodRiskLimits(derisk_drawdown=0.5, kill_drawdown=0.9)
    capped = allocate(pods, window=126, limits=nk, max_weight=0.5)
    w = capped.weights.dropna()
    assert (w.max(axis=1) <= 0.5 + 1e-9).all()  # no pod exceeds the concentration cap
    # the cap still respects the firm gross cap (never levers up)
    assert (gross_exposure(w) <= 1.0 + 1e-9).all()
