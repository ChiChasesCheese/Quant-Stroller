"""Robustness: every allocate() feature composes correctly *together*.

Each knob (de-correlation tilt, per-pod concentration cap, drawdown stop-out with relock,
firm gross cap) is unit-tested in isolation; this pins that turning them ALL on at once
still yields a causal book that jointly respects every constraint — no interaction bugs.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.allocation import PodRiskLimits, allocate, gross_exposure


def _stream(mu: float, sigma: float, n: int, seed: int) -> pd.Series:
    idx = pd.date_range("2011-01-01", periods=n, freq="B", tz="UTC")
    return pd.Series(np.random.default_rng(seed).normal(mu, sigma, n), index=idx)


def _book(n: int) -> dict[str, pd.Series]:
    # a redundant pair (a, a') plus an independent pod plus a volatile one that will draw down
    base = _stream(0.0008, 0.01, n=n, seed=1)
    return {
        "a": base,
        "a_copy": base + _stream(0.0, 0.0005, n=n, seed=9),
        "indep": _stream(0.0008, 0.01, n=n, seed=2),
        "volatile": _stream(0.0006, 0.02, n=n, seed=3),
    }


_ALL_ON = dict(
    window=126,
    decorrelate=True,
    max_weight=0.5,
    limits=PodRiskLimits(derisk_drawdown=0.05, kill_drawdown=0.075, relock=21),
)


def test_all_features_jointly_respect_every_constraint() -> None:
    res = allocate(_book(1500), **_ALL_ON)  # type: ignore[arg-type]
    w = res.weights.dropna()
    assert not w.empty
    assert (w.max(axis=1) <= 0.5 + 1e-9).all()  # per-pod concentration cap
    assert (gross_exposure(w) <= 1.0 + 1e-9).all()  # firm gross cap
    assert (w.to_numpy() >= -1e-12).all()  # long-only capital weights
    assert res.firm_return.dropna().notna().all()  # a usable book return stream


def test_full_stack_is_causal() -> None:
    pods = _book(900)
    full = allocate(pods, **_ALL_ON)  # type: ignore[arg-type]
    trunc = allocate({k: v.iloc[:600] for k, v in pods.items()}, **_ALL_ON)  # type: ignore[arg-type]
    shared = full.weights.iloc[:600].dropna().index
    pd.testing.assert_frame_equal(full.weights.loc[shared], trunc.weights.loc[shared])
