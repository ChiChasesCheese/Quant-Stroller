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


def _week_start(idx: pd.DatetimeIndex) -> np.ndarray:
    """First trading bar of each ISO week — decided from the *prior* bar's week, mirroring
    ``_month_start`` so truncation invariance holds (no ``max()`` peeking at the future)."""
    iso = idx.isocalendar()
    key = iso.year.to_numpy() * 100 + iso.week.to_numpy()
    flag = np.empty(len(idx), dtype=bool)
    flag[0] = True
    flag[1:] = key[1:] != key[:-1]
    return flag


def xs_reversal_ls(
    close: pd.DataFrame,
    *,
    lookback: int = 5,
    frac: float = 0.3,
    rebalance: str = "weekly",
) -> pd.DataFrame:
    """Cross-sectional short-horizon reversal, dollar-neutral long/short.

    Rank names by trailing ``lookback``-day log return; long the WORST movers (bottom
    ``frac``), short the BEST (top ``frac``), equal-weighted within each leg so the book
    is dollar-neutral. Rebalanced on the first bar of each week/month — weekly is the
    sweet spot for FX (over-reaction fades in 5-10d; a daily rebalance is eaten by cost).

    Signal is strictly causal: on the rebalance bar we look at ``lookback``-day log return
    ending on that bar, and hold until the next rebalance — ``VectorEngine`` shifts
    weights by one bar before applying returns, so we do not trade the bar we scored on.
    """
    if rebalance not in ("weekly", "monthly"):
        raise ValueError(f"rebalance must be 'weekly' or 'monthly', got {rebalance!r}")
    ret = np.log(close).diff(lookback)
    idx = close.index
    reb = _week_start(idx) if rebalance == "weekly" else _month_start(idx)
    w = pd.DataFrame(np.nan, index=idx, columns=close.columns, dtype=float)
    for i in np.flatnonzero(reb):
        s = ret.iloc[i].dropna()
        if len(s) < 4:  # need at least a handful of names to rank
            continue
        k = max(1, int(len(s) * frac))
        losers = s.nsmallest(k).index
        winners = s.nlargest(k).index
        row = pd.Series(0.0, index=close.columns)
        row.loc[losers] = 1.0 / k
        row.loc[winners] = -1.0 / k
        w.iloc[i] = row
    return w.ffill().fillna(0.0)
