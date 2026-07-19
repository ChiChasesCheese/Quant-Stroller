"""Spec for the weak-signal ensembling layer (Citadel-PRD F2).

The scoreboard lists survivors one at a time; the edge is *combining many weak, low-correlation
signals into one book* (the "0.3 Sharpes -> >2.0" arithmetic). This layer takes several signal
WEIGHT panels and blends them into ONE tradeable ``(dates x names)`` book, weighting each signal
by its return-stream covariance (shrinkage + decorrelation) so a redundant signal is
down-weighted. Distinct from ``portfolio.sleeves`` (which yields a return *series*, not a book)
and ``model.combine`` (which blends *feature* panels into a *score*).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.model.ensemble import combo_weights, ensemble_signals, signal_returns


def _world(seed: int = 0, n_names: int = 20, n_dates: int = 500):
    rng = np.random.default_rng(seed)
    names = [f"N{i:02d}" for i in range(n_names)]
    dates = pd.date_range("2018-01-01", periods=n_dates, freq="B", tz="UTC")
    returns = pd.DataFrame(
        rng.standard_normal((n_dates, n_names)) * 0.01, index=dates, columns=names
    )
    return returns, names, dates


def test_combo_weights_equal() -> None:
    cov = pd.DataFrame(np.eye(3), index=["a", "b", "c"], columns=["a", "b", "c"])
    w = combo_weights(cov, "equal")
    assert np.allclose(w.to_numpy(), 1 / 3)
    assert float(w.sum()) == pytest.approx(1.0)


def test_combo_weights_inverse_vol() -> None:
    cov = pd.DataFrame(np.diag([0.01, 0.04, 0.09]), index=["a", "b", "c"], columns=["a", "b", "c"])
    w = combo_weights(cov, "inverse_vol")
    # weights ∝ 1/vol = 1/sqrt(diag) = [10, 5, 3.333], normalized.
    inv = 1.0 / np.sqrt([0.01, 0.04, 0.09])
    assert np.allclose(w.to_numpy(), inv / inv.sum())


def test_min_variance_equals_inverse_variance_when_diagonal() -> None:
    cov = pd.DataFrame(np.diag([0.01, 0.04, 0.09]), index=["a", "b", "c"], columns=["a", "b", "c"])
    w = combo_weights(cov, "min_variance")
    invv = 1.0 / np.array([0.01, 0.04, 0.09])
    assert np.allclose(w.to_numpy(), invv / invv.sum(), atol=1e-6)
    assert float(w.sum()) == pytest.approx(1.0)


def test_min_variance_downweights_redundant_signal() -> None:
    # a and b are ~identical (corr .99), c independent; equal variances.
    v = 0.04
    corr = np.array([[1.0, 0.99, 0.0], [0.99, 1.0, 0.0], [0.0, 0.0, 1.0]])
    cov = pd.DataFrame(corr * v, index=["a", "b", "c"], columns=["a", "b", "c"])
    w = combo_weights(cov, "min_variance")
    # the unique signal c earns more weight than either member of the redundant pair.
    assert w["c"] > w["a"]
    assert w["c"] > w["b"]


def test_signal_returns_uses_lagged_weights() -> None:
    returns, names, dates = _world(seed=1)
    sig = pd.DataFrame(1.0 / len(names), index=dates, columns=names)
    sr = signal_returns({"s": sig}, returns)
    assert list(sr.columns) == ["s"]
    # first date has no held position -> 0 return.
    assert sr["s"].iloc[0] == pytest.approx(0.0, abs=1e-12)
    expected = (sig.shift(1) * returns).sum(axis=1, min_count=1).fillna(0.0)
    assert np.allclose(sr["s"].to_numpy(), expected.to_numpy(), equal_nan=True)


def test_ensemble_equal_is_mean_of_signals() -> None:
    returns, names, dates = _world(seed=2)
    rng = np.random.default_rng(3)
    sigs = {
        k: pd.DataFrame(rng.standard_normal((len(dates), len(names))), index=dates, columns=names)
        for k in ("s0", "s1", "s2")
    }
    book = ensemble_signals(sigs, returns, method="equal")
    mean = sum(sigs.values()) / 3.0
    assert book.shape == mean.shape
    assert np.allclose(book.to_numpy(), mean.to_numpy())


def test_ensemble_is_causal_with_window() -> None:
    returns, names, dates = _world(seed=4)
    rng = np.random.default_rng(5)
    sigs = {
        k: pd.DataFrame(rng.standard_normal((len(dates), len(names))), index=dates, columns=names)
        for k in ("s0", "s1")
    }
    full = ensemble_signals(sigs, returns, method="min_variance", window=120, min_periods=60)
    cut = 80
    sigs_c = {k: v.iloc[:-cut] for k, v in sigs.items()}
    trunc = ensemble_signals(
        sigs_c, returns.iloc[:-cut], method="min_variance", window=120, min_periods=60
    )
    # early rows identical whether or not the future exists.
    pd.testing.assert_frame_equal(trunc, full.iloc[: len(trunc)], check_names=False)


def test_ensemble_diversifies_independent_signals() -> None:
    # two independent, equal-quality signals -> the equal blend's PnL vol is lower than either
    # single signal's (the whole point of stacking uncorrelated bets).
    returns, names, dates = _world(seed=6, n_dates=1500)
    rng = np.random.default_rng(7)
    # each signal tilts toward a DISTINCT half of the universe so their PnLs are ~independent.
    a = pd.DataFrame(0.0, index=dates, columns=names)
    b = pd.DataFrame(0.0, index=dates, columns=names)
    half = len(names) // 2
    a.iloc[:, :half] = rng.standard_normal((len(dates), half))
    b.iloc[:, half:] = rng.standard_normal((len(dates), len(names) - half))
    book = ensemble_signals({"a": a, "b": b}, returns, method="equal")
    sr = signal_returns({"a": a, "b": b, "combo": book}, returns)
    assert sr["combo"].std() < min(sr["a"].std(), sr["b"].std())
