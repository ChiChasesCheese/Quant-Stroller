"""Market-agnostic cross-sectional factors.

These operate on any :class:`~quant.data.panel.UniversePanel`'s adjusted close (a date x code
panel with non-member cells already NaN'd), so a factor is written once and runs on US, A-share,
or any market whose data layer produces the panel contract — the per-market dirty work (jqdata
pre_close adjustment vs Yahoo, different index files) stays in the respective panel builder.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _month_start(idx: pd.DatetimeIndex) -> np.ndarray:
    """First trading day of each month — decided from the *prior* bar's month, so it is strictly
    causal and (unlike a 'last day of month' max) does not shift when future bars are truncated."""
    per = pd.PeriodIndex(idx, freq="M")
    flag = np.empty(len(idx), dtype=bool)
    flag[0] = True
    flag[1:] = per[1:].to_numpy() != per[:-1].to_numpy()
    return flag


def monthly_long(
    score: pd.DataFrame, *, frac: float = 0.2, ascending: bool = False
) -> pd.DataFrame:
    """Long-only top/bottom quantile by ``score``, equal weight, rebalanced on the first trading
    day of each month (low turnover). ``ascending=True`` longs the LOWEST score (e.g. low vol)."""
    idx = score.index
    reb = _month_start(idx)
    w = pd.DataFrame(np.nan, index=idx, columns=score.columns)
    for i in np.flatnonzero(reb):
        s = score.iloc[i].dropna()
        if len(s) < 2:
            continue
        k = max(1, int(len(s) * frac))
        pick = (s.nsmallest(k) if ascending else s.nlargest(k)).index
        row = pd.Series(0.0, index=score.columns)
        row[pick] = 1.0 / k
        w.iloc[i] = row
    return w.ffill().fillna(0.0)


def low_vol_long(close: pd.DataFrame, *, lookback: int = 60, frac: float = 0.2) -> pd.DataFrame:
    """Hold the lowest trailing-vol quantile, equal weight, monthly — the robust long-side
    low-volatility anomaly. Long-only, so it is deployable in markets that forbid single-stock
    shorts (A-shares), and the trade_mode gate passes."""
    vol = close.pct_change(fill_method=None).rolling(lookback).std()
    return monthly_long(vol, frac=frac, ascending=True)
