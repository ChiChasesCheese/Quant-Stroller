"""Value-at-Risk and Expected Shortfall — the pod- and book-level loss metric.

Citadel (and every central risk desk) estimates potential loss with VaR at both the pod
and the firm-aggregate level. These are the *historical* (non-parametric) estimators —
no distributional assumption, just the empirical tail of the return stream — reported as a
positive loss magnitude. Pass a ``window`` for a causal rolling estimate (lagged one day, so
the number known at date t uses only returns observed before t), or leave it ``None`` for a
single full-sample scalar.

VaR answers "on a bad day (the worst ``level`` fraction), how much do I lose?"; Expected
Shortfall (CVaR) answers "and when it is that bad, how much on average?" — ES >= VaR always,
and ES is the coherent risk measure VaR is not.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _check_level(level: float) -> None:
    if not 0.0 < level < 1.0:
        raise ValueError("level must be in (0, 1), e.g. 0.05 for 5% VaR")


def value_at_risk(
    returns: pd.Series, *, level: float = 0.05, window: int | None = None
) -> float | pd.Series:
    """Historical Value-at-Risk: the magnitude of the ``level``-quantile loss.

    Full-sample (``window=None``) returns a scalar; with ``window`` returns a causal rolling
    Series (the trailing ``window``-quantile, negated to a positive loss, lagged one day)."""
    _check_level(level)
    if window is None:
        return float(-returns.dropna().quantile(level))
    q = returns.rolling(window, min_periods=window).quantile(level)
    return (-q).shift(1)


def expected_shortfall(
    returns: pd.Series, *, level: float = 0.05, window: int | None = None
) -> float | pd.Series:
    """Expected Shortfall (CVaR): the average loss in the worst ``level`` fraction of days.

    The mean of the returns at or below the ``level``-quantile, as a positive loss. Full-sample
    (``window=None``) returns a scalar; with ``window`` returns a causal rolling Series."""
    _check_level(level)

    def _es(x: np.ndarray) -> float:
        if x.size == 0:
            return float("nan")  # no data -> undefined (match value_at_risk, never crash)
        thr = np.quantile(x, level)
        tail = x[x <= thr]
        return float(-tail.mean()) if tail.size else 0.0

    if window is None:
        return _es(returns.dropna().to_numpy(dtype=float))
    return returns.rolling(window, min_periods=window).apply(_es, raw=True).shift(1)
