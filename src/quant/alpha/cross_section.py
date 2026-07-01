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


def idio_vol(close: pd.DataFrame, market: pd.Series, *, lookback: int = 60) -> pd.DataFrame:
    """Rolling idiosyncratic (CAPM-residual) volatility per name.

    Idio vol is the std of ``r_i - beta_i * r_m`` over ``lookback`` bars, computed
    vectorized via the algebraic identity
    ``Var(residual) = Var(r_i) * (1 - corr(r_i, r_m)^2)``. Distinct from total vol
    (``low_vol_long``): a high-beta, high-total-vol name whose risk is all systematic
    has LOW idio vol. Distinct from beta (``BAB``): idio vol is what's left after beta.
    """
    r = close.pct_change(fill_method=None)
    rm = market.reindex(close.index).astype(float).pct_change()
    var_r = r.rolling(lookback).var()
    var_m = rm.rolling(lookback).var()
    cov_rm = r.rolling(lookback).cov(rm)
    denom = var_r.mul(var_m, axis=0)
    rho2 = (cov_rm**2).div(denom.replace(0.0, np.nan))
    rho2 = rho2.clip(0.0, 1.0)
    ivol_var = var_r.mul((1.0 - rho2).fillna(0.0), axis=0).clip(lower=0.0)
    return ivol_var.pow(0.5)


def low_ivol_long(
    close: pd.DataFrame,
    market: pd.Series,
    *,
    lookback: int = 60,
    frac: float = 0.2,
) -> pd.DataFrame:
    """Long the lowest CAPM-residual-vol quintile, equal weight, monthly — the
    Ang-Hodrick-Xing-Zhang (2006, JoF) idiosyncratic-volatility anomaly, long-only side.

    Regress each name's daily return on the market ``market`` over a rolling ``lookback``
    window; the std of the residual is idio vol. Rank names each month, hold the lowest
    ``frac`` quintile equal-weight. Long-only ⇒ deployable in no-short markets and
    passes the trade_mode gate. Mechanistically distinct from ``low_vol_long`` (total
    vol conflates beta with idio vol) and from betting-against-beta (which sorts on
    beta, not on residual variance).
    """
    return monthly_long(idio_vol(close, market, lookback=lookback), frac=frac, ascending=True)
