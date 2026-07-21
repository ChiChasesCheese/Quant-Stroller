"""Tests-as-spec: F4 capacity upper bounds scale CIO allocate weights (not a kill gate).

Propshop rule: capacity is an *upper-bound report* — it caps how much capital a pod may
absorb, never latches a pod to zero the way drawdown stop-out does, and never rejects a
book by itself. ``allocate(..., capacity_usd=, firm_nav=)`` reads those bounds and scales
Sharpe (or ERC) weights; ``gate_book`` forwards the same knobs at the book level.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.experiment.book import gate_book
from quant.portfolio.allocation import (
    PodRiskLimits,
    allocate,
    apply_capacity_bounds,
    gross_exposure,
)

_NO_KILL = PodRiskLimits(derisk_drawdown=0.5, kill_drawdown=0.9)


def _stream(mu: float, sigma: float, n: int = 1200, seed: int = 0) -> pd.Series:
    idx = pd.date_range("2012-01-01", periods=n, freq="B", tz="UTC")
    return pd.Series(np.random.default_rng(seed).normal(mu, sigma, n), index=idx)


def test_apply_capacity_bounds_caps_thin_pod_and_redistributes() -> None:
    # equal Sharpe weights, but pod A can only absorb 10% of firm NAV.
    w = pd.DataFrame({"A": [0.5, 0.5], "B": [0.5, 0.5]}, index=pd.RangeIndex(2))
    out = apply_capacity_bounds(w, {"A": 100_000.0, "B": float("inf")}, firm_nav=1_000_000.0)
    # A capped at capacity/NAV = 0.10; residual goes to B (headroom).
    assert (out["A"] <= 0.10 + 1e-12).all()
    assert out["A"].iloc[-1] == pytest.approx(0.10, abs=1e-12)
    assert out["B"].iloc[-1] == pytest.approx(0.90, abs=1e-12)
    np.testing.assert_allclose(out.sum(axis=1).to_numpy(), 1.0, atol=1e-12)


def test_apply_capacity_bounds_missing_pod_is_unbounded() -> None:
    w = pd.DataFrame({"A": [0.6], "B": [0.4]})
    # only A listed — B treated as +inf capacity (no silent zeroing).
    out = apply_capacity_bounds(w, {"A": 1e9}, firm_nav=1_000_000.0)
    pd.testing.assert_frame_equal(out, w.astype(float))


def test_apply_capacity_bounds_rejects_non_positive_nav() -> None:
    w = pd.DataFrame({"A": [1.0]})
    with pytest.raises(ValueError, match="firm_nav"):
        apply_capacity_bounds(w, {"A": 1e6}, firm_nav=0.0)


def test_allocate_without_capacity_matches_baseline() -> None:
    pods = {"a": _stream(0.001, 0.01, seed=1), "b": _stream(0.001, 0.01, seed=2)}
    plain = allocate(pods, window=126, limits=_NO_KILL)
    # omitting capacity knobs must be byte-identical to today's path (backward compatible).
    same = allocate(pods, window=126, limits=_NO_KILL, capacity_usd=None, firm_nav=None)
    pd.testing.assert_frame_equal(plain.weights, same.weights)


def test_allocate_scales_thin_capacity_pod_not_kill_latch() -> None:
    # star would dominate Sharpe allocation; tiny capacity only *scales* it — never a latch.
    pods = {
        "star": _stream(0.0030, 0.008, seed=1),
        "b": _stream(0.0008, 0.010, seed=2),
        "c": _stream(0.0008, 0.010, seed=3),
    }
    firm_nav = 1_000_000.0
    # star can absorb at most 5% of firm NAV; peers unbounded.
    caps = {"star": 0.05 * firm_nav, "b": float("inf"), "c": float("inf")}
    plain = allocate(pods, window=126, limits=_NO_KILL)
    capped = allocate(pods, window=126, limits=_NO_KILL, capacity_usd=caps, firm_nav=firm_nav)
    w = capped.weights.dropna()
    assert not w.empty
    assert (w["star"] <= 0.05 + 1e-9).all()
    # not a kill gate: star still receives *some* capital on days it had positive Sharpe weight.
    plain_tail = plain.weights.dropna().iloc[-100:]
    days_star_wanted = plain_tail.index[plain_tail["star"] > 1e-9]
    assert len(days_star_wanted) > 0
    assert (w.loc[days_star_wanted, "star"] > 0.0).any()
    # firm gross still respected
    assert (gross_exposure(w) <= 1.0 + 1e-9).all()
    # capacity path actually moved capital vs unconstrained
    assert plain.weights.dropna()["star"].iloc[-50:].mean() > w["star"].iloc[-50:].mean()


def test_allocate_requires_firm_nav_when_capacity_set() -> None:
    pods = {"a": _stream(0.001, 0.01, seed=1), "b": _stream(0.001, 0.01, seed=2)}
    with pytest.raises(ValueError, match="firm_nav"):
        allocate(pods, window=63, limits=_NO_KILL, capacity_usd={"a": 1e6})


def test_gate_book_forwards_capacity_without_rejecting() -> None:
    # strong independent sleeves + a capacity cap on one pod → still PASS (not a kill gate).
    pods = {f"p{i}": _stream(0.0012, 0.008, n=3024, seed=i) for i in range(3)}
    firm_nav = 500_000.0
    caps = {"p0": 50_000.0, "p1": float("inf"), "p2": float("inf")}  # p0 ≤ 10% NAV
    res = gate_book(
        pods,
        n_trials=1,
        window=252,
        limits=_NO_KILL,
        capacity_usd=caps,
        firm_nav=firm_nav,
    )
    assert res.verdict == "PASS"
    w = res.allocation.weights.dropna()
    assert (w["p0"] <= 50_000.0 / firm_nav + 1e-9).all()
    # capacity did not zero the pod for the whole sample
    assert w["p0"].iloc[-100:].mean() > 0.0
