"""Spec for Michaud resampled efficient frontier (qs-4m3).

``resampled_frontier`` Monte-Carlo resamples ``(μ, Σ)``, solves a long-only MV
frontier per draw (cvxpy QP; scipy LP cannot express the quadratic objective),
and averages weights by frontier rank. Discriminative AC: on an ill-conditioned
``Σ``, the resampled min-var book is strictly more diversified than the plug-in
long-only GMVP (smaller L∞, more non-zeros), and same seed ⇒ bitwise-identical.
"""

from __future__ import annotations

import importlib.util
import sys

import numpy as np
import pandas as pd
import pytest

from quant.risk.robust import long_only_min_variance, resampled_frontier

requires_cvxpy = pytest.mark.skipif(
    importlib.util.find_spec("cvxpy") is None, reason="cvxpy not installed ([opt] extra)"
)


def _ill_conditioned_moments() -> tuple[pd.Series, pd.DataFrame]:
    """Near-collinear low-vol pair + one noisy independent — plug-in GMVP corners on A.

    Vols of A/B are almost identical so estimation noise can swap which of the
    collinear pair wins; the plug-in optimum still puts ~0 weight on B.
    """
    names = ["A", "B", "C"]
    vols = np.array([0.10, 0.1005, 0.40])
    corr = np.array(
        [
            [1.0, 0.9995, 0.0],
            [0.9995, 1.0, 0.0],
            [0.0, 0.0, 1.0],
        ]
    )
    sigma = pd.DataFrame(np.outer(vols, vols) * corr, index=names, columns=names)
    mu = pd.Series([0.08, 0.081, 0.12], index=names)
    return mu, sigma


@requires_cvxpy
def test_michaud_property_vs_plugin_min_var() -> None:
    """Resampled min-var is more diversified than plug-in on ill-conditioned Σ."""
    mu, sigma = _ill_conditioned_moments()
    plugin = long_only_min_variance(sigma)
    frontier = resampled_frontier(mu, sigma, n_draws=150, n_points=5, sample_size=15, seed=7)
    resampled_gmv = frontier.iloc[0]

    plugin_w = plugin.to_numpy(dtype=float)
    res_w = resampled_gmv.to_numpy(dtype=float)
    assert float(np.max(np.abs(res_w))) < float(np.max(np.abs(plugin_w)))
    assert int(np.count_nonzero(res_w > 1e-6)) > int(np.count_nonzero(plugin_w > 1e-6))
    assert float(res_w.sum()) == pytest.approx(1.0, abs=1e-8)
    assert float(res_w.min()) >= -1e-8


@requires_cvxpy
def test_same_seed_bitwise_identical() -> None:
    mu, sigma = _ill_conditioned_moments()
    a = resampled_frontier(mu, sigma, n_draws=30, n_points=4, sample_size=20, seed=42)
    b = resampled_frontier(mu, sigma, n_draws=30, n_points=4, sample_size=20, seed=42)
    assert np.array_equal(a.to_numpy(), b.to_numpy())


@requires_cvxpy
def test_different_seed_changes_result() -> None:
    mu, sigma = _ill_conditioned_moments()
    a = resampled_frontier(mu, sigma, n_draws=30, n_points=4, sample_size=20, seed=1)
    b = resampled_frontier(mu, sigma, n_draws=30, n_points=4, sample_size=20, seed=2)
    assert not np.array_equal(a.to_numpy(), b.to_numpy())


@requires_cvxpy
def test_frontier_shape_budget_and_long_only() -> None:
    mu, sigma = _ill_conditioned_moments()
    n_points = 6
    frontier = resampled_frontier(mu, sigma, n_draws=20, n_points=n_points, sample_size=25, seed=0)
    assert frontier.shape == (n_points, 3)
    assert list(frontier.columns) == ["A", "B", "C"]
    for _, row in frontier.iterrows():
        assert float(row.sum()) == pytest.approx(1.0, abs=1e-7)
        assert float(row.min()) >= -1e-8


@requires_cvxpy
def test_plugin_long_only_min_var_concentrates() -> None:
    """Sanity: plug-in long-only GMVP on the fixture is corner-like (high L∞)."""
    _, sigma = _ill_conditioned_moments()
    w = long_only_min_variance(sigma)
    assert float(w.sum()) == pytest.approx(1.0, abs=1e-8)
    assert float(w.min()) >= -1e-8
    assert float(w.max()) > 0.9  # concentrated on the lower-vol of the collinear pair
    assert float(w["B"]) < 1e-6  # collinear sibling gets ~0 at the plug-in optimum


def test_missing_cvxpy_raises_clear_runtime_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "cvxpy", None)
    mu, sigma = _ill_conditioned_moments()
    with pytest.raises(RuntimeError, match=r"cvxpy|\[opt\]"):
        long_only_min_variance(sigma)
    with pytest.raises(RuntimeError, match=r"cvxpy|\[opt\]"):
        resampled_frontier(mu, sigma, n_draws=2, n_points=2, sample_size=10, seed=0)


def test_input_validation() -> None:
    mu, sigma = _ill_conditioned_moments()
    with pytest.raises(ValueError, match="seed"):
        resampled_frontier(mu, sigma, n_draws=2, n_points=2, sample_size=10, seed=None)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="sample_size"):
        resampled_frontier(mu, sigma, n_draws=2, n_points=2, sample_size=1, seed=0)
    with pytest.raises(ValueError, match="n_draws"):
        resampled_frontier(mu, sigma, n_draws=0, n_points=2, sample_size=10, seed=0)
