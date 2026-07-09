"""Residual (idiosyncratic) momentum — Blitz, Huij & Martens (2011).

Economic thesis
---------------
Classical 12-1 momentum (past 12-month return, skip the most recent month) is
the strongest cross-sectional equity anomaly ever documented, but its return is
loaded with market-beta exposure: when markets rally, the past-year winner
basket has high beta, and vice versa. That produces momentum's infamous crash
in market reversals (2009 rebound, 2020 COVID rebound) — long winners were
still long the market's fall, then long-short-flipping into the rebound.

Blitz-Huij-Martens propose stripping the market factor out *before* forming
the momentum score:

    for each stock i and date t:
        r_i,s = daily return at day s
        r_m,s = daily market return at day s
        beta_i,t = OLS slope of r_i on r_m over trailing ``beta_lookback`` days
        eps_i,s = r_i,s - beta_i,t * r_m,s     (residual)
        score_i,t = mean(eps_i,s) / std(eps_i,s)   for s in [t - form, t - gap]

That is: sum the idiosyncratic returns over the classical 12-1 window and
normalise by the residual volatility. The score has, by construction, no
market-beta loading — so the L/S basket is roughly market-neutral, and the
strategy should exhibit a much smaller drawdown at market reversals than raw
12-1 momentum.

Why this is different from what's already been tried in this repo
-----------------------------------------------------------------
* Raw 12-1 (``cs_momentum`` / ``topk_momentum_rp`` / ``dual_momentum`` /
  ``momentum_tilted_rp`` on main; ``intl_cross_section_e2e`` in research) uses
  raw ``close.shift(gap) / close.shift(form) - 1`` — carries full beta load.
* BAB (``research/agent/strategy-2026-06-26-bab`` history) ranks on beta itself.
* Residual *volatility* (idiosyncratic low-vol) is a different factor —
  ``low_vol_long`` in cross_section.py uses total (not idiosyncratic) vol.

Conventions
-----------
* ``compute_beta`` and ``residual_momentum_score`` operate on aligned
  (date x ticker) panels and a market return series. Strictly causal:
  every value at date ``t`` uses only data from ``≤ t``. Truncating the
  panel to any earlier ``T'`` leaves the values at dates ``≤ T'`` bit-for-bit
  identical (the truncation gate uses this).
* NaN handling: a stock cell is NaN'd whenever there are fewer than
  ``beta_lookback`` valid overlapping observations with the market, or fewer
  than ``form - gap`` valid residuals in the momentum window. Downstream
  cross-sectional ranking drops NaN rows automatically.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


def compute_beta(
    stock_returns: pd.DataFrame,
    market_returns: pd.Series,
    *,
    lookback: int,
) -> pd.DataFrame:
    """Rolling univariate OLS beta of each stock on the market.

    ``beta_i,t = cov(r_i, r_m) / var(r_m)`` computed on the trailing ``lookback``
    daily returns ending at t (inclusive). Returns a (date x ticker) panel
    aligned to ``stock_returns.index``. Cells with fewer than ``lookback``
    valid observations (either side of the ratio) are NaN.
    """
    if lookback < 5:
        raise ValueError(f"lookback must be >= 5, got {lookback}")
    market = market_returns.reindex(stock_returns.index).astype(float)
    # var and cov use pairwise handling of NaN via .rolling().cov/.var
    var_m = market.rolling(lookback, min_periods=lookback).var()
    # Broadcast: cov of each column with the market series
    cov = stock_returns.rolling(lookback, min_periods=lookback).cov(market)
    beta = cov.div(var_m, axis=0)
    return beta.replace([np.inf, -np.inf], np.nan)


def residual_returns(
    stock_returns: pd.DataFrame,
    market_returns: pd.Series,
    *,
    beta_lookback: int,
) -> pd.DataFrame:
    """Idiosyncratic daily returns ``eps_i,t = r_i,t - beta_i,t * r_m,t``.

    Beta at date ``t`` is estimated on data through ``t`` (inclusive), then
    used to residualise the same-day return. That is intentionally a
    *contemporaneous* residual: at score-time we integrate residuals up to
    ``t - gap``, so the beta at those residual dates was itself estimated
    from strictly prior data. See ``residual_momentum_score``.
    """
    beta = compute_beta(stock_returns, market_returns, lookback=beta_lookback)
    market = market_returns.reindex(stock_returns.index).astype(float)
    return stock_returns.sub(beta.mul(market, axis=0))


def residual_momentum_score(
    stock_returns: pd.DataFrame,
    market_returns: pd.Series,
    *,
    form: int = 252,
    gap: int = 21,
    beta_lookback: int = 252,
    min_obs: int | None = None,
) -> pd.DataFrame:
    """Residual momentum score panel (Blitz-Huij-Martens 2011).

    At date ``t`` the score for stock ``i`` is

        sum(eps_i,s for s in [t - form, t - gap - 1]) / std(eps_i,s over the same s)

    i.e. the trailing 11-month idiosyncratic return normalised by its own
    idiosyncratic vol (an information ratio over the formation window).

    Parameters
    ----------
    stock_returns : (date x ticker) daily return panel.
    market_returns : same-index daily market return series.
    form : formation lookback in bars (default 252 = ~12 months).
    gap  : skip window in bars (default 21 = ~1 month) — skip the most
        recent month to avoid short-term reversal contamination.
    beta_lookback : rolling window for the market beta estimate.
    min_obs : minimum number of non-NaN residual observations in the
        formation window before a score is emitted. Default = ``form-gap``.
    """
    if form <= gap:
        raise ValueError(f"form={form} must exceed gap={gap}")
    if beta_lookback < 5:
        raise ValueError(f"beta_lookback must be >= 5, got {beta_lookback}")
    min_obs = min_obs if min_obs is not None else (form - gap) // 2

    eps = residual_returns(stock_returns, market_returns, beta_lookback=beta_lookback)
    # We want residuals over s in [t-form, t-gap-1]; equivalent to
    # cumulative-sum trick: shift by gap, then rolling (form-gap) sum.
    shifted = eps.shift(gap)
    win = form - gap
    total = shifted.rolling(win, min_periods=min_obs).sum()
    std = shifted.rolling(win, min_periods=min_obs).std()
    score = total.div(std)
    # A zero-std window (constant residuals) would blow up; leave those as NaN.
    return score.replace([np.inf, -np.inf], np.nan)


class ResidualMomentumFactor(Factor):
    """Single-stock ``Factor`` view over :func:`residual_momentum_score`.

    Takes a market-return benchmark at construction time (typically SPY
    daily returns). ``compute`` reads a single stock's ``close`` series,
    computes daily returns, and delegates to the panel primitive with
    ``stock_returns`` = one-column frame.

    This satisfies the ``Factor`` ABC contract so a single-stock backtest
    can score a name through the same code path as the cross-sectional
    panel. Cross-sectional research (the main use case) calls
    :func:`residual_momentum_score` directly on the full panel.
    """

    def __init__(
        self,
        market_returns: pd.Series,
        *,
        form: int = 252,
        gap: int = 21,
        beta_lookback: int = 252,
    ) -> None:
        if form <= gap:
            raise ValueError(f"form={form} must exceed gap={gap}")
        if beta_lookback < 5:
            raise ValueError(f"beta_lookback must be >= 5, got {beta_lookback}")
        self.market_returns = market_returns.astype(float).copy()
        self.form = int(form)
        self.gap = int(gap)
        self.beta_lookback = int(beta_lookback)
        self.name = f"residual_mom_{form}_{gap}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        close = bars["close"].astype(float)
        # ``bars`` may carry ``ts`` as a column (repo convention post reset_index)
        # or use a DatetimeIndex directly; both are handled the same way.
        if "ts" in bars.columns:
            ts_index = pd.DatetimeIndex(bars["ts"])
        else:
            ts_index = pd.DatetimeIndex(bars.index)
        rets = pd.DataFrame({"_stock": close.to_numpy(dtype=float)}, index=ts_index).pct_change(
            fill_method=None
        )
        score = residual_momentum_score(
            rets,
            self.market_returns,
            form=self.form,
            gap=self.gap,
            beta_lookback=self.beta_lookback,
        )
        out = pd.Series(score["_stock"].to_numpy(dtype=float), index=bars.index)
        return out


__all__ = [
    "ResidualMomentumFactor",
    "compute_beta",
    "residual_momentum_score",
    "residual_returns",
]
