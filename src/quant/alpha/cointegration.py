"""Engle-Granger cointegration primitives for pairs / statistical-arbitrage.

Pairs trading rests on a structural idea, not a price pattern. Two assets
driven by a common economic factor — two oil majors, two money-center banks,
two payment networks — share a *common stochastic trend*. Each leg on its own
is I(1) (a random walk; its level is unforecastable), but a particular linear
combination of them, the cointegration residual or **spread**, is I(0):
stationary and mean-reverting. We trade the spread, not the legs — short it
when it is stretched rich, buy it when stretched cheap — and harvest the
convergence back to the long-run equilibrium. The market direction of the two
legs cancels, so the book is dollar-neutral with near-zero beta.

This module supplies the causal primitives:

  - :func:`hedge_ratio`  — Engle-Granger step 1: OLS of ``y`` on ``x``.
  - :func:`spread`       — the residual ``y - (alpha + beta*x)``.
  - :func:`rolling_zscore` — standardize the spread against its own trailing
    window (the trade trigger).
  - :func:`half_life`    — Ornstein-Uhlenbeck reversion speed, in bars.
  - :func:`adf_tstat`    — (Augmented) Dickey-Fuller t-statistic of a series,
    a stationarity diagnostic (more negative ⇒ more mean-reverting). We
    compute it with plain ``numpy`` least squares because ``statsmodels`` is
    not a dependency of this project.

None of these functions peeks ahead: ``rolling_zscore`` uses only a trailing
window, and the rest are pointwise / full-sample statistics meant for the
*training* leg of a walk-forward. The one genuine leak risk lives in how a
caller uses :func:`hedge_ratio`: fitting it on the whole sample and then
"trading" that same sample is in-sample cheating. The backtest harness fits
``(alpha, beta)`` on a training window and applies it out of sample. See
``research/pairs_trading.md``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


def hedge_ratio(y: pd.Series, x: pd.Series) -> tuple[float, float]:
    """OLS fit ``y = alpha + beta * x``; returns ``(alpha, beta)``.

    This is Engle-Granger step 1. Rows where either series is NaN are dropped
    (so leading not-yet-listed bars are ignored). Pass *log* prices for a
    ratio-style spread that is symmetric in percentage terms.
    """
    df = pd.concat([y, x], axis=1).dropna()
    if len(df) < 2:
        raise ValueError("need >= 2 aligned non-NaN observations for hedge ratio")
    yv = df.iloc[:, 0].to_numpy(dtype=float)
    xv = df.iloc[:, 1].to_numpy(dtype=float)
    design = np.column_stack([np.ones_like(xv), xv])
    coef, *_ = np.linalg.lstsq(design, yv, rcond=None)
    return float(coef[0]), float(coef[1])


def spread(y: pd.Series, x: pd.Series, alpha: float, beta: float) -> pd.Series:
    """Cointegration residual ``y - (alpha + beta * x)``, aligned to ``y``."""
    return (y - (alpha + beta * x)).rename("spread")


def rolling_zscore(s: pd.Series, window: int) -> pd.Series:
    """Trailing z-score of ``s`` over ``window`` bars (population std, ddof=0).

    ``z_t = (s_t - mean(s[t-window+1 .. t])) / std(s[t-window+1 .. t])``. The
    window ends at ``t`` (includes the current bar), which is standard for
    pairs trading and is causal as long as the resulting position is executed
    on the *next* bar — the backtest enforces that one-bar lag. Where the
    trailing std is zero (a flat window) the z-score is NaN rather than ``inf``.
    """
    if window < 2:
        raise ValueError(f"window must be >= 2, got {window}")
    mean = s.rolling(window).mean()
    std = s.rolling(window).std(ddof=0).replace(0.0, np.nan)
    return ((s - mean) / std).rename("zscore")


def half_life(s: pd.Series) -> float:
    """Ornstein-Uhlenbeck half-life of mean reversion, in bars.

    Fits ``Δs_t = c + k * s_{t-1}`` by OLS; the continuous-time reversion speed
    is ``-k`` and the half-life is ``ln(2) / -k``. Returns ``+inf`` when the
    series is not mean-reverting (``k >= 0``), i.e. there is no pull back to a
    mean. A short half-life (days to a few weeks) is what a tradeable pair
    looks like.
    """
    s = s.dropna()
    if len(s) < 3:
        return float("inf")
    lag = s.shift(1)
    delta = s - lag
    df = pd.concat([delta, lag], axis=1).dropna()
    delta_v = df.iloc[:, 0].to_numpy(dtype=float)
    lag_v = df.iloc[:, 1].to_numpy(dtype=float)
    design = np.column_stack([np.ones_like(lag_v), lag_v])
    coef, *_ = np.linalg.lstsq(design, delta_v, rcond=None)
    k = float(coef[1])
    if k >= 0.0:
        return float("inf")
    return float(np.log(2.0) / -k)


def adf_tstat(s: pd.Series, lags: int = 1) -> float:
    """(Augmented) Dickey-Fuller t-statistic for a unit root in ``s``.

    Regresses ``Δs_t = c + gamma * s_{t-1} + Σ_i delta_i * Δs_{t-i} + e_t`` and
    returns the t-statistic of ``gamma``. Under a unit root (random walk)
    ``gamma == 0`` and the statistic sits near zero; for a stationary,
    strongly mean-reverting spread ``gamma`` is sharply negative and the
    statistic goes very negative. We deliberately return the raw statistic
    rather than a p-value: this project does not ship the MacKinnon critical-
    value tables, and for pair *screening* a relative ranking by t-statistic
    (plus economic linkage and half-life) is what matters. As a rule of thumb,
    the Engle-Granger 5% critical value for a residual-based test with one
    regressor is around -3.3.
    """
    if lags < 0:
        raise ValueError(f"lags must be >= 0, got {lags}")
    arr = s.dropna().to_numpy(dtype=float)
    dy = np.diff(arr)
    y_lag = arr[:-1]
    n = len(dy)
    rows = n - lags
    if rows < lags + 3:
        return float("nan")
    target = dy[lags:]
    cols = [np.ones(rows), y_lag[lags:]]
    for i in range(1, lags + 1):
        cols.append(dy[lags - i : n - i])
    design = np.column_stack(cols)
    coef, *_ = np.linalg.lstsq(design, target, rcond=None)
    resid = target - design @ coef
    dof = rows - design.shape[1]
    if dof <= 0:
        return float("nan")
    sigma2 = float(resid @ resid) / dof
    xtx_inv = np.linalg.inv(design.T @ design)
    se_gamma = float(np.sqrt(sigma2 * xtx_inv[1, 1]))
    if se_gamma == 0.0:
        return float("nan")
    return float(coef[1] / se_gamma)


class RollingZScore(Factor):
    """Trailing z-score of ``close`` — the spread-deviation signal of a pair.

    Feed it a bars frame whose ``close`` column is a cointegration spread
    (see :func:`spread`) and it returns how many trailing standard deviations
    the spread currently sits from its own mean. Reusable as a generic
    standardization factor for any mean-reverting series.
    """

    def __init__(self, window: int = 60) -> None:
        if window < 2:
            raise ValueError(f"window must be >= 2, got {window}")
        self.window = int(window)
        self.name = f"zscore_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        return rolling_zscore(bars["close"].astype(float), self.window)
