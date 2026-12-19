"""News-elasticity top-state (top-escape signal #5, qs-tp1).

Marginal names keep posting good news but do not rise: the market stops responding to good news — no marginal
buyer left. Encoded as an *aggregate* breadth state (single-name sentiment
timing is a standing REJECT, qs-byn): the daily cross-sectional rank-IC between
today's news sentiment and the NEXT day's return, smoothed, then z-scored
against its own trailing history. When the elasticity collapses below its norm
the state ramps toward 1 (stand down).

Causality: the IC at day ``s`` pairs sentiment at ``s`` with the return over
``(s, s+1]`` — that pair is only known at ``s+1``, so the smoothed elasticity at
``t`` includes pairs with ``s <= t-1`` (one-bar stamp lag applied here; the
``TopOverlay`` adds its own action lag on top).

Pre-declared GUARD (spec): must beat a plain %-above-MA200 breadth baseline
through the same overlay gate, or it is breadth in a costume -> REJECT.
"""

from __future__ import annotations

import pandas as pd


def news_elasticity_state(
    sentiment: pd.DataFrame,
    close: pd.DataFrame,
    *,
    ic_window: int = 63,
    baseline_days: int = 504,
    z_on: float = 0.5,
    z_full: float = 2.0,
    min_names: int = 10,
) -> pd.Series:
    """``(dates,)`` state in [0,1]: 0 while news moves prices, 1 when it stops.

    ``sentiment`` is a wide date x code panel of same-day news polarity;
    ``close`` the matching price panel. Days with fewer than ``min_names``
    joint observations contribute no IC (NaN, skipped by the smoother).
    """
    sentiment = sentiment.reindex(index=close.index)
    ret_fwd = close.pct_change(fill_method=None).shift(-1)
    joint = sentiment.notna() & ret_fwd.notna()
    ic = sentiment.rank(axis=1).corrwith(ret_fwd.rank(axis=1), axis=1)
    ic[joint.sum(axis=1) < min_names] = float("nan")
    # pair (sent_s, ret_{s+1}) is known at s+1 -> stamp the IC one bar later
    ic = ic.shift(1)
    elasticity = ic.rolling(ic_window, min_periods=max(2, ic_window // 2)).mean()
    roll = elasticity.rolling(baseline_days, min_periods=max(3, baseline_days // 4))
    z = (elasticity - roll.mean()) / roll.std(ddof=0)
    z = z.replace([float("inf"), float("-inf")], 0.0)
    # collapse below its own history (-z large) ramps the state toward 1
    state = ((-z - z_on) / (z_full - z_on)).clip(0.0, 1.0).fillna(0.0)
    return state.rename("news_elasticity_state")
