"""Level-2 path signatures + pairwise cross-signatures (lead-lag signed area).

Faithful to the upstream ``Dataset_Sig._sig_level2`` / ``_sig_cross`` in
Yoontae6719/Signature-Informed-Transformer-For-Asset-Allocation.
"""

from __future__ import annotations

import numpy as np


def sig_level2(path: np.ndarray) -> np.ndarray:
    """Truncated signature of a 1-D path: (ΔX, ∫ X dX) ≈ level-1 + level-2."""
    p = np.asarray(path, dtype=np.float64)
    return np.array([p[-1] - p[0], np.sum(p[:-1] * np.diff(p))], dtype=np.float32)


def sig_cross(pj: np.ndarray, pk: np.ndarray) -> np.ndarray:
    """Second-order cross term ∫ Pj dPk (signed-area proxy for lead-lag)."""
    dj = np.diff(pj, prepend=pj[0])
    dk = np.diff(pk, prepend=pk[0])
    return np.array([np.sum(np.cumsum(dj)[:-1] * dk[1:])], dtype=np.float32)


def build_window_features(prices: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Compute per-asset and pairwise signatures over one price window.

    Parameters
    ----------
    prices : (W, D) array of prices over the lookback window.

    Returns
    -------
    x_sigs : (D, 2)
    cross_sigs : (D, D, 1)
    """
    w, d = prices.shape
    del w
    x = np.stack([sig_level2(prices[:, j]) for j in range(d)], axis=0)
    cross = np.zeros((d, d, 1), dtype=np.float32)
    for j in range(d):
        for k in range(d):
            if j == k:
                continue
            cross[j, k] = sig_cross(prices[:, j], prices[:, k])
    return x, cross


def calendar_feats(dates: np.ndarray) -> np.ndarray:
    """Business-day calendar features in [-0.5, 0.5], shape (H, 3).

    Mirrors upstream ``time_features(..., freq='B')``: day-of-week / day-of-month /
    day-of-year.
    """
    import pandas as pd

    idx = pd.DatetimeIndex(dates)
    feats = np.stack(
        [
            idx.dayofweek.to_numpy() / 6.0 - 0.5,
            (idx.day.to_numpy() - 1) / 30.0 - 0.5,
            (idx.dayofyear.to_numpy() - 1) / 365.0 - 0.5,
        ],
        axis=1,
    ).astype(np.float32)
    return feats
