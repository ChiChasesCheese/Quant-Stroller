"""Funding leverage-saturation top-state — the crypto analog of top-escape signal #2.

Social-sentiment tops in crypto have a directly measurable market print: perp funding.
Retail euphoria = crowded leveraged longs = funding running persistently hot vs
its own history. The primitive is the equal-weight mean of the annualized
funding panel (:func:`quant.data.funding.panel.annualized_funding` — interval-
regime aware), z-scored against a trailing baseline and ramped onto the
``TopOverlay`` contract.

PIT: a funding print is known at its settlement; a daily row aggregates the
events settled that UTC day, so the state at ``t`` is known by ``t``'s close —
contemporaneous, with the ``TopOverlay`` one-bar action lag on top.
"""

from __future__ import annotations

import pandas as pd


def funding_saturation_state(
    ann_funding: pd.DataFrame,
    *,
    baseline_days: int = 365,
    smooth_days: int = 21,
    z_on: float = 1.0,
    z_full: float = 3.0,
) -> pd.Series:
    """``(dates,)`` state in [0,1]: 0 while funding is normal, 1 in a leverage blitz.

    ``ann_funding`` is a date x symbol panel of annualized funding. The market
    gauge is its equal-weight cross-sectional mean, z-scored against a trailing
    ``baseline_days`` window and then smoothed over ``smooth_days`` — a single
    hot print is noise; *persistently* hot funding is the crowded-long signature
    the ramp fires on. Warmup / no-data days read 0.0 (risk-on — the overlay
    never acts on a data gap).
    """
    market = ann_funding.mean(axis=1)
    roll = market.rolling(baseline_days, min_periods=max(3, baseline_days // 4))
    z = (market - roll.mean()) / roll.std(ddof=0)
    z = z.replace([float("inf"), float("-inf")], 0.0)
    z_persistent = z.rolling(smooth_days, min_periods=max(2, smooth_days // 2)).mean()
    state = ((z_persistent - z_on) / (z_full - z_on)).clip(0.0, 1.0).fillna(0.0)
    return state.rename("funding_saturation_state")
