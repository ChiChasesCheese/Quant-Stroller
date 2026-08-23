"""Sample weights for overlapping labels — de Prado's average uniqueness (AFML ch.4).

An h-day forward label stamped at row ``t`` is *alive* over the business days ``(t, t+h]``.
With daily rows, about h labels are alive at any moment, so an equal-weight fit counts each
underlying outcome ~h times and overstates the effective sample size by the same factor.
The fix is to weight each row by the mean, over its own life, of ``1 / concurrency``:
a label nothing overlaps weighs 1; a label in the middle of a fully overlapping run weighs
~1/h; labels at the edges weigh more because fewer neighbours share their days.

Pure function of the index and the horizon — it does not look at features or targets, so it
can be computed once per training set and handed to :func:`quant.model.learners.fit_predict`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def uniqueness_weights(index: pd.DatetimeIndex, *, horizon: int) -> pd.Series:
    """Average uniqueness of each row's h-day forward label, on ``index``.

    Concurrency is counted on the business-day calendar spanned by ``index`` (not on row
    positions), so a caller who thinned the rows to one per horizon gets weight 1 back —
    the labels genuinely no longer overlap.
    """
    if horizon <= 0:
        raise ValueError("horizon must be a positive number of business days")
    idx = pd.DatetimeIndex(index)
    if len(idx) == 0:
        return pd.Series(dtype=float, index=idx)
    grid = pd.bdate_range(idx.min(), idx.max() + pd.tseries.offsets.BDay(horizon))
    if idx.tz is not None:
        grid = grid.tz_localize(idx.tz) if grid.tz is None else grid.tz_convert(idx.tz)
    pos = grid.get_indexer(idx)
    if (pos < 0).any():  # a non-business-day stamp: snap forward onto the grid
        pos = np.searchsorted(grid.values, idx.values)
    # label i is alive on grid days pos[i]+1 .. pos[i]+horizon (inclusive)
    diff = np.zeros(len(grid) + 1)
    np.add.at(diff, pos + 1, 1.0)
    np.add.at(diff, np.minimum(pos + horizon + 1, len(grid)), -1.0)
    concurrency = np.cumsum(diff)[:-1]
    inv = np.where(concurrency > 0, 1.0 / np.maximum(concurrency, 1.0), 0.0)
    csum = np.concatenate([[0.0], np.cumsum(inv)])
    lo = pos + 1
    hi = np.minimum(pos + horizon + 1, len(grid))
    weights = (csum[hi] - csum[lo]) / np.maximum(hi - lo, 1)
    return pd.Series(weights, index=idx, name="uniqueness")
