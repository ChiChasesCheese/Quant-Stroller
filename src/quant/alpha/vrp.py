"""Variance Risk Premium (VRP).

Economic thesis
---------------
The CBOE VIX is the risk-neutral expectation of S&P 500 30-day variance
implied by a strip of out-of-the-money S&P 500 options. Its square is
the implied variance over the next 30 calendar days, annualized:

    IV²_t = (VIX_t / 100)²            (decimal annualized variance)

The *physical* expectation — what variance actually realizes — is well
approximated by a trailing rolling-window variance of equity log returns:

    RV²_t = Var_{[t-w, t]}(log r_s) * periods_per_year

The Variance Risk Premium is the wedge between the two:

    VRP_t = IV²_t - RV²_t

When VRP > 0, option writers are charging more than what variance turns
out to cost — they collect a premium for bearing variance risk. Bollerslev,
Tauchen & Zhou (RFS 2009) and Carr & Wu (RFS 2009) document a robust
positive cross-sectional correlation between current VRP and forward
equity index returns of 1-3 months ahead: a large positive VRP forecasts
positive equity excess returns. Conversely VRP turns deeply negative
in panic regimes (Sep-Dec 2008, Mar 2020) when realized variance
overshoots even an already-elevated VIX, and those readings predict
poor forward returns.

This module ships the building blocks (raw implied variance, trailing
realized variance, the VRP series itself); the timing strategy that
trades on the sign of VRP lives at :mod:`quant.strategy.vrp_timing`.

Causality discipline
--------------------
- ``implied_var_from_vix`` is a memoryless transform on the **closing**
  VIX print at bar t. No window, no shift.
- ``realized_var`` is a trailing window of log returns through t. The
  rolling stat at bar t therefore uses ``log(close_t / close_{t-1})``
  and the (w-1) returns before that. No future leakage.
- Any downstream signal that compares VRP_t against a threshold must
  *also* shift by one bar before executing — i.e. trade VRP_{t-1} at
  close_t. The :class:`~quant.strategy.vrp_timing.VRPTiming` strategy
  enforces this via its ``lag=1`` default.

References
----------
- Bollerslev, Tauchen, Zhou (2009), "Expected Stock Returns and Variance
  Risk Premia", Review of Financial Studies 22 (11): 4463-4492.
- Carr, Wu (2009), "Variance Risk Premiums", Review of Financial Studies
  22 (3): 1311-1341.
- CBOE (2019), "VIX White Paper", https://cdn.cboe.com/api/global/us_indices/governance/Volatility_Index_Methodology_Cboe_Volatility_Index.pdf
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


def implied_var_from_vix(vix_close: pd.Series) -> pd.Series:
    """Convert VIX closing levels (percent-points) to decimal annualized variance.

    VIX is quoted in percent-points of annualized volatility (e.g. 18.5 = 18.5 %).
    Squaring (VIX/100) gives decimal annualized variance directly comparable to a
    rolling RV estimator.
    """
    return (vix_close.astype(float) / 100.0) ** 2


def realized_var(
    close: pd.Series,
    window: int = 21,
    periods_per_year: int = 252,
) -> pd.Series:
    """Annualized trailing realized variance of log returns over ``window`` bars.

    21 trading days ≈ 30 calendar days, matching VIX's horizon. Uses population
    variance (ddof=0) so a constant series cleanly returns 0 rather than NaN.
    The first ``window`` bars are NaN by rolling-window convention.
    """
    if window < 2:
        raise ValueError(f"window must be >= 2, got {window}")
    logret = np.log(close.astype(float) / close.astype(float).shift(1))
    return logret.rolling(window).var(ddof=0) * periods_per_year


def variance_risk_premium(
    vix_close: pd.Series,
    equity_close: pd.Series,
    rv_window: int = 21,
    periods_per_year: int = 252,
) -> pd.Series:
    """VRP = IV²(VIX) - RV²(equity, trailing window).

    Both series must share a sorted index. The output index follows
    ``equity_close.index``; VIX is reindexed to that grid via ffill so a
    missing VIX print (rare) takes the previous close.
    """
    iv = implied_var_from_vix(vix_close).reindex(equity_close.index).ffill()
    rv = realized_var(equity_close, rv_window, periods_per_year)
    return iv - rv


class VRPFactor(Factor):
    """Variance Risk Premium as a Factor.

    The factor needs both a VIX series and an equity close series, but the
    Factor ABC's :meth:`compute` only sees ``bars``. So callers must pass a
    ``bars`` DataFrame that includes a ``vix_close`` column alongside the
    standard equity ``close``. The typical pipeline merges the two upstream
    (see ``research/vrp_backtest.py``).
    """

    def __init__(self, rv_window: int = 21, periods_per_year: int = 252) -> None:
        if rv_window < 2:
            raise ValueError(f"rv_window must be >= 2, got {rv_window}")
        if periods_per_year <= 0:
            raise ValueError(f"periods_per_year must be > 0, got {periods_per_year}")
        self.rv_window = int(rv_window)
        self.periods_per_year = int(periods_per_year)
        self.name = f"vrp_{rv_window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        if "vix_close" not in bars.columns:
            raise KeyError(
                "VRPFactor expects bars to include a 'vix_close' column "
                "(merge VIX onto equity bars upstream)."
            )
        return variance_risk_premium(
            vix_close=bars["vix_close"],
            equity_close=bars["close"],
            rv_window=self.rv_window,
            periods_per_year=self.periods_per_year,
        )
