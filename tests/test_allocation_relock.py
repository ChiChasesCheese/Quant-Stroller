"""Tests-as-spec for the pod-replacement lifecycle (relock).

The permanent kill latch euthanizes a book over a long sample; the real platform onboards
a fresh pod to take a terminated one's slot. ``relock`` models that: after a kill the slot
reopens once a cooldown passes, with the high-water mark reset (a fresh pod takes over).
``relock=0`` (default) keeps the permanent-latch behavior byte-for-byte.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.allocation import PodRiskLimits, allocate, pod_stopout


def _ret(vals: list[float]) -> pd.Series:
    idx = pd.date_range("2020-01-01", periods=len(vals), freq="B", tz="UTC")
    return pd.Series(vals, index=idx, dtype=float)


def _stream(mu: float, sigma: float, n: int, seed: int) -> pd.Series:
    idx = pd.date_range("2010-01-01", periods=n, freq="B", tz="UTC")
    return pd.Series(np.random.default_rng(seed).normal(mu, sigma, n), index=idx)


def test_relock_brings_a_killed_pod_back_after_cooldown() -> None:
    # blow through the 7.5% kill, then recover steadily
    r = _ret([0.0, -0.04, -0.04] + [0.03] * 15)
    perm = pod_stopout(r, PodRiskLimits())  # relock=0 -> permanent latch
    back = pod_stopout(r, PodRiskLimits(relock=5))  # slot reopens after a cooldown
    assert (back == 0.0).any()  # it was killed
    assert perm.iloc[-1] == 0.0  # permanent latch stays out for good
    assert back.iloc[-1] == 1.0  # but a replacement pod took the slot


def test_relock_default_is_unchanged_permanent_latch() -> None:
    r = _ret([0.0, -0.04, -0.04] + [0.03] * 15)
    pd.testing.assert_series_equal(pod_stopout(r), pod_stopout(r, PodRiskLimits(relock=0)))


def test_relock_is_causal() -> None:
    r = _ret([0.0, -0.04, -0.04] + [0.03] * 15)
    full = pod_stopout(r, PodRiskLimits(relock=5))
    trunc = pod_stopout(r.iloc[:6], PodRiskLimits(relock=5))
    pd.testing.assert_series_equal(full.iloc[:6], trunc)


def test_relock_keeps_the_book_invested_over_a_long_sample() -> None:
    # volatile pods that the permanent latch would euthanize over ~10 years
    pods = {f"p{i}": _stream(0.0008, 0.013, n=2520, seed=i) for i in range(3)}
    perm = allocate(pods, window=252)  # default permanent kill
    alive = allocate(pods, window=252, limits=PodRiskLimits(relock=21))
    perm_tail = perm.weights.dropna().abs().sum(axis=1).iloc[-120:].mean()
    alive_tail = alive.weights.dropna().abs().sum(axis=1).iloc[-120:].mean()
    assert alive_tail > 0.0  # replacements keep capital deployed
    assert alive_tail > perm_tail  # clearly more invested than the bleeding permanent book
