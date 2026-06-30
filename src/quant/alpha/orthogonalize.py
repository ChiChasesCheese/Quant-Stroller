"""Decorrelate a set of alpha signals before combining them.

Combining correlated signals double-counts the same bet; the elite-fund habit (WorldQuant's
101 alphas average ~16% pairwise correlation *by design*; Kakushadze) is to drive the signals
toward mutual orthogonality first. Two transforms on a ``(observations x signals)`` panel:

- :func:`symmetric_orthogonalize` — Löwdin / ZCA whitening: ``X_c · Σ^{-1/2}``. Order-invariant
  (no signal is privileged by position) and the orthonormal set *closest* to the originals, so
  it distorts each signal the least. The natural default for decorrelating a pool of alphas.
- :func:`gram_schmidt_orthogonalize` — sequential residualization: keep the first signal, strip
  its component from the second, strip both from the third, … Order-*dependent* (the first
  signal is privileged), but useful when there is a deliberate priority among signals.

Both demean each column first, so "orthogonal" means "uncorrelated". Distinct from
``allocation.correlation_penalty``, which leaves the signals alone and only down-weights
correlated *sleeves* at the capital-allocation step.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

_EPS = 1e-12


def symmetric_orthogonalize(signals: pd.DataFrame) -> pd.DataFrame:
    """Löwdin / ZCA symmetric orthogonalization — order-invariant signal decorrelation.

    Demeans each column, then applies ``Σ^{-1/2}`` (``Σ`` the columns' covariance) so the output
    columns are mutually uncorrelated with unit variance (identity covariance). Among all such
    whitenings this one stays closest to the original signals, and it treats every signal
    symmetrically — permuting the input columns just permutes the output. A degenerate
    (collinear / zero-variance) direction is zeroed rather than amplified, so a singular
    covariance does not blow up."""
    cols = signals.columns
    x = signals.to_numpy(dtype=float)
    xc = x - x.mean(axis=0, keepdims=True)
    n = xc.shape[0]
    cov = (xc.T @ xc) / n
    evals, evecs = np.linalg.eigh(cov)
    # 1/sqrt on healthy eigenvalues; a near-zero (degenerate) direction gets 0, not infinity
    inv_sqrt_vals = np.where(evals > _EPS, 1.0 / np.sqrt(np.where(evals > _EPS, evals, 1.0)), 0.0)
    inv_sqrt = evecs @ np.diag(inv_sqrt_vals) @ evecs.T
    out = xc @ inv_sqrt
    return pd.DataFrame(out, index=signals.index, columns=cols)


def gram_schmidt_orthogonalize(signals: pd.DataFrame) -> pd.DataFrame:
    """Gram-Schmidt sequential orthogonalization — order-dependent signal decorrelation.

    Demeans each column, keeps the first signal, and residualizes each later signal against the
    ones already orthogonalized (projecting out their component). The output columns are mutually
    orthogonal (uncorrelated). The first signal is privileged (kept intact) and the result depends
    on column order — use when the signals have a deliberate priority; otherwise prefer
    :func:`symmetric_orthogonalize`. A signal fully explained by earlier ones collapses to ~0."""
    cols = signals.columns
    x = signals.to_numpy(dtype=float)
    xc = x - x.mean(axis=0, keepdims=True)
    out = np.zeros_like(xc)
    for k in range(xc.shape[1]):
        v = xc[:, k].copy()
        for j in range(k):
            uj = out[:, j]
            denom = float(uj @ uj)
            if denom > _EPS:
                v = v - (float(uj @ xc[:, k]) / denom) * uj
        out[:, k] = v
    return pd.DataFrame(out, index=signals.index, columns=cols)
