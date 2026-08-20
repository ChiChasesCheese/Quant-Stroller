"""Market-agnostic cross-sectional factors.

These operate on any market's adjusted close panel (a ``Mapping[str, pd.DataFrame]``-shaped
``(date x code)`` frame with non-member cells already NaN'd — see
:func:`quant.data.panel.ohlcv_panels`), so a factor is written once and runs on US, A-share,
or any market whose data layer produces that shape — the per-market dirty work (jqdata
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


def monthly_long_short(
    score: pd.DataFrame, *, frac: float = 0.2, ascending: bool = False
) -> pd.DataFrame:
    """Dollar-neutral cross-sectional long-short by ``score``: long the top ``frac`` quantile,
    short the bottom, each leg equal-weight to +1/-1 gross, rebalanced on the first trading day of
    each month. ``ascending=True`` flips which tail is the long leg (long the LOWEST score). The
    long-short twin of :func:`monthly_long` — use it where the market allows single-name shorts
    (US/crypto/FX), and the reversal/BAB/size effects that need both legs to express."""
    idx = score.index
    reb = _month_start(idx)
    w = pd.DataFrame(np.nan, index=idx, columns=score.columns)
    for i in np.flatnonzero(reb):
        s = score.iloc[i].dropna()
        if len(s) < 4:
            continue
        k = max(1, int(len(s) * frac))
        top = (s.nsmallest(k) if ascending else s.nlargest(k)).index
        bot = (s.nlargest(k) if ascending else s.nsmallest(k)).index
        row = pd.Series(0.0, index=score.columns)
        row[top] = 0.5 / k
        row[bot] = -0.5 / k
        w.iloc[i] = row
    return w.ffill().fillna(0.0)


def reversal_score(close: pd.DataFrame, *, lookback: int = 21) -> pd.DataFrame:
    """Short-term reversal score: the *negative* trailing return over ``lookback`` bars, so the
    biggest recent losers score highest (the classic small-cap 1-week / 1-month mean reversion).
    Strictly causal — uses only close through ``t``."""
    return -close.pct_change(lookback, fill_method=None)


def momentum_score(close: pd.DataFrame, *, lookback: int = 252, gap: int = 21) -> pd.DataFrame:
    """Cross-sectional momentum score: the trailing return from ``t-lookback`` to ``t-gap`` (the
    canonical 12-1 momentum — skip the most recent ``gap`` bars to sidestep short-term reversal)."""
    lagged = close.shift(gap)
    return lagged.pct_change(lookback - gap, fill_method=None)


def high_52w_score(close: pd.DataFrame, *, lookback: int = 252) -> pd.DataFrame:
    """52-week-high proximity: ``close / rolling_max(close, lookback)`` ∈ (0, 1]; names trading
    nearest their trailing high score highest (George-Hwang anchoring effect). Causal."""
    return close / close.rolling(lookback, min_periods=lookback // 2).max()


def illiquidity_score(
    close: pd.DataFrame, volume: pd.DataFrame, *, lookback: int = 21
) -> pd.DataFrame:
    """Rolling Amihud (2002) illiquidity: trailing mean of ``|return| / dollar-volume`` over
    ``lookback`` bars, per name. High = price moves a lot per dollar traded (illiquid) — the
    (date x code) time-varying version of :func:`quant.data.liquidity.amihud_illiquidity`, so a
    monthly long of the high-illiquidity tail expresses the illiquidity premium. Causal."""
    rets = close.pct_change(fill_method=None).abs()
    dvol = close * volume.reindex(index=close.index, columns=close.columns)
    daily = rets / dvol.where(dvol > 0.0)
    return daily.rolling(lookback, min_periods=max(2, lookback // 2)).mean() * 1e6
