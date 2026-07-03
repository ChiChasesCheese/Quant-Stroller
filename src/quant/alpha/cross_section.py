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


def idiosyncratic_vol(close: pd.DataFrame, *, lookback: int = 60) -> pd.DataFrame:
    """Trailing residual (idiosyncratic) volatility of each name vs an equal-weight market proxy.

    For each date ``t`` and each name ``i``, fits the identity
    ``r_i = alpha + beta * r_m + eps`` on the past ``lookback`` bars and returns
    ``std(eps)`` — the piece of the name's variance the market cannot explain.
    Computed vectorially from rolling covariance / variance (equivalently
    ``ivol^2 = var(r_i) - beta^2 * var(r_m)``), so it is O(N * T) not O(N * T * L).

    The market proxy is the equal-weight cross-sectional mean of the panel's own
    returns — a survivorship-neutral definition that requires no external index
    series. NaN input names simply do not contribute to that day's market bar.

    Strictly causal: everything is a trailing rolling statistic on returns known
    at or before ``t``. This is the raw feature — apply :func:`lag` or the
    harness's built-in shift(1) before pairing it with next-bar returns.
    """
    ret = close.pct_change(fill_method=None)
    market = ret.mean(axis=1)  # equal-weight market proxy
    # Population (ddof=0) means all three of E[r_m^2], E[r_i^2], E[r_i r_m] are
    # computed the same way, so var_m and cov_im stay consistent when we form
    # beta = cov / var. Mixing pandas' default sample-variance (ddof=1) here with
    # our own product-of-means covariance introduces an n/(n-1) mismatch that
    # leaves a spurious IVOL floor even on perfectly co-linear names.
    var_m = market.rolling(lookback).var(ddof=0)
    var_i = ret.rolling(lookback).var(ddof=0)
    m_mean = market.rolling(lookback).mean()
    i_mean = ret.rolling(lookback).mean()
    ri_rm = ret.mul(market, axis=0)
    cov_im = ri_rm.rolling(lookback).mean().sub(i_mean.mul(m_mean, axis=0), axis=0)
    var_m_safe = var_m.replace(0.0, np.nan)
    beta = cov_im.div(var_m_safe, axis=0)
    resid_var = var_i.sub(beta.pow(2).mul(var_m, axis=0), axis=0)
    # numerical noise can push a tiny residual below zero — clip before sqrt
    resid_var = resid_var.clip(lower=0.0)
    return np.sqrt(resid_var)


def low_ivol_long(close: pd.DataFrame, *, lookback: int = 60, frac: float = 0.2) -> pd.DataFrame:
    """Hold the lowest trailing-idiosyncratic-vol quantile, equal weight, monthly.

    The long-side of the Ang-Hodrick-Xing-Zhang (2006) idiosyncratic-vol anomaly:
    stocks with LOW residual (after removing market beta) volatility earn
    positive risk-adjusted returns. Distinct from low total vol (which is
    dominated by low beta = BAB); this isolates the pure IDIOSYNCRATIC piece.

    Long-only — deployable where single-stock shorts are banned (A-shares) and
    the trade_mode gate passes.
    """
    ivol = idiosyncratic_vol(close, lookback=lookback)
    return monthly_long(ivol, frac=frac, ascending=True)
