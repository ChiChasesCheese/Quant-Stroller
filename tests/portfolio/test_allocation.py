"""Tests-as-spec for the central two-tier risk + capital-allocation layer.

Mirrors the conventions in test_risk_overlay.py / test_sleeves.py: causal
decisions (a future bar cannot move today's exposure), synthetic high-SNR
streams for the breadth law, and explicit edge cases.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.portfolio.allocation import (
    AllocationResult,
    PodRiskLimits,
    allocate,
    cap_gross,
    gross_exposure,
    net_exposure,
    pod_stopout,
    rolling_sharpe_weights,
)


def _ret(vals: list[float]) -> pd.Series:
    idx = pd.date_range("2020-01-01", periods=len(vals), freq="B", tz="UTC")
    return pd.Series(vals, index=idx, dtype=float)


def _stream(mu: float, sigma: float, n: int = 5040, seed: int = 0) -> pd.Series:
    idx = pd.date_range("2010-01-01", periods=n, freq="B", tz="UTC")
    return pd.Series(np.random.default_rng(seed).normal(mu, sigma, n), index=idx)


# ---- PodRiskLimits / cap_gross guards --------------------------------------


def test_pod_risk_limits_require_ordered_drawdown_bands() -> None:
    with pytest.raises(ValueError, match="derisk_drawdown"):
        PodRiskLimits(derisk_drawdown=0.10, kill_drawdown=0.05)


def test_pod_risk_limits_reject_derisk_scale_outside_unit_interval() -> None:
    with pytest.raises(ValueError, match="derisk_scale"):
        PodRiskLimits(derisk_scale=1.0)
    with pytest.raises(ValueError, match="derisk_scale"):
        PodRiskLimits(derisk_scale=-0.1)


def test_pod_risk_limits_reject_negative_relock() -> None:
    with pytest.raises(ValueError, match="relock"):
        PodRiskLimits(relock=-1)


def test_cap_gross_rejects_non_positive_max_gross() -> None:
    idx = pd.date_range("2020-01-01", periods=1, freq="B", tz="UTC")
    w = pd.DataFrame({"a": [0.5], "b": [0.5]}, index=idx)
    with pytest.raises(ValueError, match="max_gross"):
        cap_gross(w, max_gross=0.0)
    with pytest.raises(ValueError, match="max_gross"):
        cap_gross(w, max_gross=-1.0)


# ---- pod_stopout (EPIC A2) -------------------------------------------------


def test_pod_stopout_starts_fully_invested() -> None:
    r = _ret([0.001] * 20)
    assert pod_stopout(r, PodRiskLimits()).iloc[0] == 1.0


def test_pod_stopout_derisks_in_band_then_recovers() -> None:
    # peak at 1.0, then drawdown reaches ~5.9% (past 5% de-risk, short of 7.5% kill),
    # then recovers (drawdown is measured from the running equity peak)
    r = _ret([0.0, -0.03, -0.03] + [0.05] * 10)
    scale = pod_stopout(r, PodRiskLimits(derisk_drawdown=0.05, kill_drawdown=0.075))
    assert (scale == 0.5).any()  # de-risked while in the band
    assert (scale == 0.0).sum() == 0  # never killed
    assert scale.iloc[-1] == 1.0  # back to full after recovery (not latched)


def test_pod_stopout_kills_permanently() -> None:
    # drawdown blows through 7.5%; a later full recovery must NOT un-kill it
    r = _ret([0.0, -0.04, -0.04] + [0.10] * 8)
    scale = pod_stopout(r, PodRiskLimits(derisk_drawdown=0.05, kill_drawdown=0.075))
    assert scale.iloc[-1] == 0.0  # latched off for the rest of the sample
    assert (scale == 0.0).any()


def test_pod_stopout_is_causal() -> None:
    r = _ret([0.0, -0.04, -0.04] + [0.10] * 8)
    full = pod_stopout(r, PodRiskLimits())
    trunc = pod_stopout(r.iloc[:6], PodRiskLimits())
    pd.testing.assert_series_equal(full.iloc[:6], trunc)


def test_pod_stopout_inert_when_never_breached() -> None:
    r = _ret([0.001] * 50)
    assert (pod_stopout(r, PodRiskLimits()) == 1.0).all()


# ---- firm exposure + gross cap (EPIC A3/A4) --------------------------------


def test_gross_and_net_exposure() -> None:
    idx = pd.date_range("2020-01-01", periods=2, freq="B", tz="UTC")
    w = pd.DataFrame({"a": [0.6, 0.6], "b": [-0.4, -0.4]}, index=idx)
    assert np.allclose(gross_exposure(w), 1.0)  # |0.6| + |0.4|
    assert np.allclose(net_exposure(w), 0.2)  # 0.6 - 0.4


def test_cap_gross_only_scales_down() -> None:
    idx = pd.date_range("2020-01-01", periods=2, freq="B", tz="UTC")
    over = pd.DataFrame({"a": [1.5, 1.5], "b": [1.5, 1.5]}, index=idx)  # gross 3.0
    capped = cap_gross(over, max_gross=1.0)
    assert np.allclose(gross_exposure(capped), 1.0)  # scaled down to the cap
    under = pd.DataFrame({"a": [0.2, 0.2], "b": [0.1, 0.1]}, index=idx)  # gross 0.3
    # already under the cap → left untouched, never levered up
    pd.testing.assert_frame_equal(cap_gross(under, max_gross=1.0), under)


# ---- rolling_sharpe_weights (EPIC B1) --------------------------------------


def test_rolling_sharpe_weights_favor_the_higher_sharpe_pod() -> None:
    good = _stream(0.0015, 0.008, seed=1)  # high Sharpe
    poor = _stream(0.0001, 0.02, seed=2)  # low Sharpe
    w = rolling_sharpe_weights(pd.DataFrame({"good": good, "poor": poor}), window=126).dropna()
    # capital tilts to the better pod on average (a single window is too noisy to assert on)
    assert w["good"].mean() > w["poor"].mean()


def test_rolling_sharpe_weights_rows_sum_to_one_or_zero() -> None:
    w = rolling_sharpe_weights(
        pd.DataFrame({"a": _stream(0.0008, 0.01, seed=1), "b": _stream(0.0008, 0.01, seed=2)}),
        window=126,
    )
    sums = w.dropna().sum(axis=1)
    ok = ((sums - 1.0).abs() < 1e-9) | (sums.abs() < 1e-9)
    assert ok.all()


def test_rolling_sharpe_weights_are_causal() -> None:
    a, b = _stream(0.0008, 0.01, n=600, seed=1), _stream(0.0008, 0.02, n=600, seed=2)
    full = rolling_sharpe_weights(pd.DataFrame({"a": a, "b": b}), window=63)
    trunc = rolling_sharpe_weights(pd.DataFrame({"a": a.iloc[:400], "b": b.iloc[:400]}), window=63)
    shared = full.iloc[:400].dropna().index
    pd.testing.assert_frame_equal(full.loc[shared], trunc.loc[shared])


# ---- allocate (EPIC B3) — the top-level pod book ---------------------------


def test_allocate_returns_book_and_audit_panels() -> None:
    pods = {"a": _stream(0.0008, 0.01, n=1000, seed=1), "b": _stream(0.0008, 0.01, n=1000, seed=2)}
    res = allocate(pods, window=126)
    assert isinstance(res, AllocationResult)
    assert set(res.weights.columns) == {"a", "b"}
    assert res.firm_return.notna().any()
    # the book is never levered beyond the firm gross cap (default 1.0)
    assert (gross_exposure(res.weights).dropna() <= 1.0 + 1e-9).all()


def test_allocate_zeros_a_killed_pod() -> None:
    n = 600
    healthy = _stream(0.0010, 0.004, n=n, seed=1)  # low-vol & steady -> rarely self-kills
    # a pod that suffers a deep, permanent drawdown early → must be killed and stay at 0 capital
    blown = healthy.copy()
    blown.iloc[50:70] = -0.02  # a sustained loss streak well past the 7.5% kill line
    res = allocate(
        {"healthy": healthy, "blown": blown},
        window=63,
        limits=PodRiskLimits(derisk_drawdown=0.05, kill_drawdown=0.075),
    )
    tail = res.weights.dropna().iloc[-50:]
    assert (tail["blown"] == 0.0).all()  # killed pod latched out of the book
    assert tail["healthy"].mean() > 0.0  # survivor keeps capital


def test_allocate_breadth_lifts_sharpe() -> None:
    # combining uncorrelated equal-quality pods raises the book Sharpe toward sqrt(N).
    # disable stop-outs so the test isolates breadth/allocation (a permanent kill latch
    # would otherwise euthanize these high-vol pods over a 20y sample — see allocate docs)
    pods = {f"p{i}": _stream(0.0016, 0.008, n=5040, seed=i) for i in range(3)}
    res = allocate(pods, window=252, limits=PodRiskLimits(derisk_drawdown=0.95, kill_drawdown=0.99))
    book = res.firm_return.dropna()
    s_book = book.mean() / book.std() * np.sqrt(252)
    singles = [r.mean() / r.std() * np.sqrt(252) for r in pods.values()]
    # clearly beats the best single pod; in the neighbourhood of sqrt(3) ~ 1.73
    assert s_book > max(singles)
    assert s_book / np.mean(singles) > 1.3


def test_allocate_is_causal() -> None:
    a, b = _stream(0.0008, 0.01, n=600, seed=1), _stream(0.0008, 0.02, n=600, seed=2)
    full = allocate({"a": a, "b": b}, window=63)
    trunc = allocate({"a": a.iloc[:400], "b": b.iloc[:400]}, window=63)
    shared = full.weights.iloc[:400].dropna().index
    pd.testing.assert_frame_equal(full.weights.loc[shared], trunc.weights.loc[shared])
