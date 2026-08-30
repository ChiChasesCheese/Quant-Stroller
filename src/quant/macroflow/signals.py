"""OOS predictions -> gate-ready position weights.

The engine lags weights one bar, so row ``t`` carries the position taken *into* ``t+1``.
A day the model never scored is flat, never the last known bet: forward-filling a stale
prediction would quietly turn a 15-year OOS study into a buy-and-hold with gaps.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

MODES = ("long_flat", "long_short")


def timing_weights(
    preds: pd.Series,
    *,
    asset: str,
    mode: str = "long_flat",
    index: pd.DatetimeIndex | None = None,
) -> pd.DataFrame:
    """One-column weight frame from a prediction series."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; choose from {MODES}")
    s = preds if index is None else preds.reindex(index)
    sign = np.sign(s.to_numpy(dtype=float))
    sign = np.nan_to_num(sign, nan=0.0)
    w = sign if mode == "long_short" else np.clip(sign, 0.0, 1.0)
    return pd.DataFrame({asset: w}, index=s.index)
