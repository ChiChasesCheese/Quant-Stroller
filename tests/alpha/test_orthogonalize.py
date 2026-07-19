"""Tests-as-spec for alpha signal orthogonalization (decorrelate signals before combining).

The Kakushadze/WorldQuant "deliberately near-orthogonal alphas" idea, as a transform: turn a
set of correlated signals into mutually uncorrelated ones so a combination doesn't double-count
the same bet. Two flavours — symmetric (Löwdin / ZCA whitening: order-invariant, stays as close
as possible to the originals) and Gram-Schmidt (sequential residualization: order-dependent).
Distinct from `allocation.correlation_penalty`, which only *down-weights* correlated sleeves.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.orthogonalize import (
    gram_schmidt_orthogonalize,
    symmetric_orthogonalize,
)


def _correlated_panel(seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    n = 500
    base = rng.normal(size=n)
    a = base + 0.1 * rng.normal(size=n)
    b = 0.9 * base + 0.3 * rng.normal(size=n)  # strongly correlated with a
    c = rng.normal(size=n)  # independent
    idx = pd.date_range("2020-01-01", periods=n, freq="D")
    return pd.DataFrame({"a": a, "b": b, "c": c}, index=idx)


# ---- symmetric (Löwdin / ZCA) -----------------------------------------------


def test_symmetric_output_has_identity_covariance() -> None:
    out = symmetric_orthogonalize(_correlated_panel())
    cov = np.cov(out.to_numpy().T, ddof=0)
    assert np.allclose(cov, np.eye(3), atol=1e-8)  # decorrelated + unit variance


def test_symmetric_is_order_invariant() -> None:
    panel = _correlated_panel()
    base = symmetric_orthogonalize(panel)
    perm = ["c", "a", "b"]
    permuted = symmetric_orthogonalize(panel[perm])
    # orthogonalizing a reordered set just reorders the same columns (no ordering bias)
    assert np.allclose(permuted.to_numpy(), base[perm].to_numpy(), atol=1e-8)


def test_symmetric_decorrelates_a_correlated_pair() -> None:
    panel = _correlated_panel()
    assert panel.corr().loc["a", "b"] > 0.8  # strongly correlated going in
    out = symmetric_orthogonalize(panel)
    assert abs(out.corr().loc["a", "b"]) < 1e-8  # uncorrelated coming out


def test_symmetric_survives_a_collinear_signal() -> None:
    panel = _correlated_panel()
    panel["dup"] = panel["a"]  # perfectly collinear -> singular covariance
    out = symmetric_orthogonalize(panel)
    assert np.isfinite(out.to_numpy()).all()  # zeroed degenerate direction, no blow-up


# ---- Gram-Schmidt -----------------------------------------------------------


def test_gram_schmidt_columns_are_mutually_orthogonal() -> None:
    out = gram_schmidt_orthogonalize(_correlated_panel())
    g = out.to_numpy().T @ out.to_numpy()
    off_diag = g - np.diag(np.diag(g))
    assert np.allclose(off_diag, 0.0, atol=1e-8)


def test_gram_schmidt_keeps_the_first_signal() -> None:
    panel = _correlated_panel()
    out = gram_schmidt_orthogonalize(panel)
    demeaned_first = panel["a"] - panel["a"].mean()
    assert np.allclose(out["a"].to_numpy(), demeaned_first.to_numpy(), atol=1e-9)


def test_gram_schmidt_is_order_dependent() -> None:
    panel = _correlated_panel()
    base = gram_schmidt_orthogonalize(panel)
    perm = ["c", "a", "b"]
    permuted = gram_schmidt_orthogonalize(panel[perm])
    # unlike the symmetric version, reordering changes the result (not a mere permutation)
    assert not np.allclose(permuted[["a", "b", "c"]].to_numpy(), base.to_numpy(), atol=1e-6)


def test_gram_schmidt_collapses_a_collinear_signal_to_zero() -> None:
    panel = _correlated_panel()
    panel["dup"] = panel["a"]  # fully explained by an earlier column
    out = gram_schmidt_orthogonalize(panel)
    assert np.allclose(out["dup"].to_numpy(), 0.0, atol=1e-8)
