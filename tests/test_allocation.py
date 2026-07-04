"""Tests-as-spec for the central two-tier risk + capital-allocation layer.

Mirrors the conventions in test_risk_overlay.py / test_sleeves.py: causal
decisions (a future bar cannot move today's exposure), synthetic high-SNR
streams for the breadth law, and explicit edge cases.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.allocation import (
    AllocationResult,
    PodRiskLimits,
    allocate,
    cap_gross,
    erc_weights,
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


# ---- erc_weights — equal-risk-contribution pod weights ---------------------


def test_erc_weights_inverse_vol_for_uncorrelated_pods() -> None:
    # two independent pods with vol 1:2 — ERC degenerates to inverse-vol, so the calm
    # pod carries ~2/3 of the capital and each valid row is fully invested (sums to 1)
    calm = _stream(0.0, 0.01, n=1500, seed=1)
    wild = _stream(0.0, 0.02, n=1500, seed=2)
    w = erc_weights(pd.DataFrame({"calm": calm, "wild": wild}), window=252).dropna()
    assert np.allclose(w.sum(axis=1), 1.0)
    assert abs(w["calm"].mean() - 2.0 / 3.0) < 0.03
    assert abs(w["wild"].mean() - 1.0 / 3.0) < 0.03


def test_erc_weights_warmup_rows_have_no_allocation() -> None:
    # mirror rolling_sharpe_weights: the first full window is estimation-only and the
    # estimate is lagged one day, so rows 0..window-1 are NaN and row `window` is the
    # first allocated one (its covariance uses returns 0..window-1 — nothing from today)
    panel = pd.DataFrame(
        {"a": _stream(0.0, 0.01, n=300, seed=1), "b": _stream(0.0, 0.02, n=300, seed=2)}
    )
    w = erc_weights(panel, window=252)
    assert w.iloc[:252].isna().all().all()
    assert w.iloc[252].notna().all()


def test_erc_weights_equal_vol_pods_get_equal_weights() -> None:
    # N independent pods with identical vol — nobody carries more risk, so ERC = 1/N
    pods = {f"p{i}": _stream(0.0, 0.01, n=800, seed=i) for i in range(4)}
    w = erc_weights(pd.DataFrame(pods), window=252).dropna()
    assert np.allclose(w.mean(), 0.25, atol=0.02)
    assert np.allclose(w.sum(axis=1), 1.0)


def test_erc_weights_downweight_a_correlated_cluster() -> None:
    # what separates ERC from naive inverse-vol: two pods sharing one driver are jointly
    # redundant, so the independent equal-vol pod must carry MORE capital than either twin
    rng = np.random.default_rng(7)
    idx = pd.date_range("2015-01-01", periods=1000, freq="B", tz="UTC")
    driver = rng.normal(0.0, 0.01, 1000)
    twin_a = pd.Series(driver + rng.normal(0.0, 0.002, 1000), index=idx)
    twin_b = pd.Series(driver + rng.normal(0.0, 0.002, 1000), index=idx)
    solo = pd.Series(rng.normal(0.0, 0.0102, 1000), index=idx)  # matches the twins' total vol
    w = erc_weights(pd.DataFrame({"twin_a": twin_a, "twin_b": twin_b, "solo": solo}), window=252)
    means = w.dropna().mean()
    assert means["solo"] > means["twin_a"]
    assert means["solo"] > means["twin_b"]


def test_erc_weights_are_causal() -> None:
    a, b = _stream(0.0, 0.01, n=600, seed=1), _stream(0.0, 0.02, n=600, seed=2)
    panel = pd.DataFrame({"a": a, "b": b})
    full = erc_weights(panel, window=63)
    # truncating the tail must not change earlier weights (no dependence on the future)...
    trunc = erc_weights(panel.iloc[:400], window=63)
    pd.testing.assert_frame_equal(full.iloc[:400], trunc)
    # ...and no weight may use the same day's return: perturbing the LAST row's returns
    # can influence nothing (the final weight row is estimated through t-1 only)
    bumped = panel.copy()
    bumped.iloc[-1] = 0.25
    pd.testing.assert_frame_equal(erc_weights(bumped, window=63), full)


def test_erc_weights_zero_variance_pod_gets_no_capital() -> None:
    # a dead pod (constant returns over the trailing window) has no risk to parity-weight:
    # it gets 0 — never NaN/inf — and the live pods still normalize to a fully-invested row
    live_a = _stream(0.0, 0.01, n=200, seed=1)
    live_b = _stream(0.0, 0.01, n=200, seed=2)
    dead = pd.Series(0.0, index=live_a.index)
    w = erc_weights(pd.DataFrame({"a": live_a, "b": live_b, "dead": dead}), window=63).dropna(
        how="all"
    )
    assert (w["dead"] == 0.0).all()
    assert np.isfinite(w.to_numpy()).all()
    assert np.allclose(w.sum(axis=1), 1.0)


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
