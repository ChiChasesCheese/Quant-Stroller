"""Depth-2 path-signature window features, vectorised.

The official SIT code computes, per rolling price window ``p`` of length ``W``
(one column per asset):

* own-signature (2 numbers per asset)::

      s1 = p[-1] - p[0]                       # level-1 increment
      s2 = sum(p[:-1] * diff(p))              # discrete integral p dp (level-2 term)

* cross-signature (1 number per ordered asset pair ``(j, k)``, 0 on the diagonal)::

      c_jk = sum((p_j[:-1] - p_j[0]) * diff(p_k))   # discrete integral (p_j - p_j0) dp_k

``c_jk`` is the level-2 signature cross term of the joint path — the asymmetric
part of ``(c_jk, c_kj)`` is the discrete Levy area, which encodes lead-lag: it is
positive when ``j`` tends to move before ``k``. The official implementation loops
over samples, horizon steps and asset pairs in Python and therefore needs an
offline cache; here each window is computed exactly once with einsum, which makes
the cache unnecessary (equivalence is pinned by tests against a straight port of
the official loops).
"""

from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]


def window_signatures(prices: FloatArray, window: int) -> tuple[FloatArray, FloatArray]:
    """Signature features for every rolling window of ``prices``.

    Args:
        prices: ``(T, D)`` price levels, one row per day, one column per asset.
        window: window length ``W`` (the official code uses 60).

    Returns:
        ``(own, cross)`` where ``own[s, j] = (s1, s2)`` and ``cross[s, j, k] = c_jk``
        for the window ``prices[s : s + window]``; shapes ``(T-W+1, D, 2)`` and
        ``(T-W+1, D, D)`` with ``cross[..., j, j] = 0``.
    """
    if prices.ndim != 2:
        raise ValueError(f"prices must be (T, D), got shape {prices.shape}")
    n_days, _ = prices.shape
    if window < 2 or window > n_days:
        raise ValueError(f"window must be in [2, {n_days}], got {window}")

    # (n_win, W, D) view — no copy.
    win = sliding_window_view(prices, window, axis=0).transpose(0, 2, 1)

    increments = np.diff(win, axis=1)  # (n_win, W-1, D)
    s1 = win[:, -1, :] - win[:, 0, :]
    s2 = np.einsum("nwd,nwd->nd", win[:, :-1, :], increments)
    own = np.stack([s1, s2], axis=-1)

    # c_jk = sum_t (p_j[t] - p_j[0]) * (p_k[t+1] - p_k[t]),  t = 0..W-2
    demeaned = win[:, :-1, :] - win[:, :1, :]  # (n_win, W-1, D)
    cross = np.einsum("nwj,nwk->njk", demeaned, increments)
    diag = np.arange(cross.shape[1])
    cross[:, diag, diag] = 0.0
    return own, cross
