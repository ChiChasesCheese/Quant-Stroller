"""Residual-momentum cross-sectional portfolio strategy.

Blitz-Huij-Martens (2011): rank a stock universe on beta-neutralised (residual)
momentum and hold the top quantile, equal-weight, monthly. The residualisation
strips out the market-factor return that plagues raw 12-1 momentum, so the
long-only basket is expected to lose materially less at market reversals
(2009 / 2020 rebounds) than the classic winner-only book.

This module is the deployable ``PortfolioStrategy`` (long-only, so it satisfies
the trade_mode gate on any market including A-shares). The dollar-neutral
long-short version — which needs shortability — is exposed as a research
helper in :func:`residual_momentum_ls_weights` for the US S&P 500 backtest,
and mirrors the same score panel.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.residual_momentum import residual_momentum_score
from quant.strategy.portfolio_base import PortfolioStrategy


def _month_start_mask(idx: pd.DatetimeIndex) -> np.ndarray:
    """First trading day of each month (strictly causal: derived from the *prior*
    bar's month so it does not shift when the panel is truncated on the right)."""
    if len(idx) == 0:
        return np.array([], dtype=bool)
    per = pd.PeriodIndex(idx, freq="M")
    flag = np.empty(len(idx), dtype=bool)
    flag[0] = True
    flag[1:] = per[1:].to_numpy() != per[:-1].to_numpy()
    return flag


def residual_momentum_long_weights(
    close: pd.DataFrame,
    market_returns: pd.Series,
    *,
    form: int = 252,
    gap: int = 21,
    beta_lookback: int = 252,
    frac: float = 0.2,
) -> pd.DataFrame:
    """Long-only top-``frac`` quantile of residual momentum, equal-weight, monthly.

    Row sums to ~1.0 on rebalance days and forward-fills between them.
    """
    if not 0.0 < frac <= 1.0:
        raise ValueError(f"frac must be in (0, 1], got {frac}")
    rets = close.pct_change(fill_method=None)
    score = residual_momentum_score(
        rets,
        market_returns,
        form=form,
        gap=gap,
        beta_lookback=beta_lookback,
    )
    idx = score.index
    assert isinstance(idx, pd.DatetimeIndex)
    reb = _month_start_mask(idx)
    w = pd.DataFrame(np.nan, index=idx, columns=score.columns)
    for i in np.flatnonzero(reb):
        s = score.iloc[i].dropna()
        if len(s) < 2:
            continue
        k = max(1, int(len(s) * frac))
        pick = s.nlargest(k).index
        row = pd.Series(0.0, index=score.columns)
        row[pick] = 1.0 / k
        w.iloc[i] = row.to_numpy()
    return w.ffill().fillna(0.0)


def residual_momentum_ls_weights(
    close: pd.DataFrame,
    market_returns: pd.Series,
    *,
    form: int = 252,
    gap: int = 21,
    beta_lookback: int = 252,
    frac: float = 0.2,
) -> pd.DataFrame:
    """Dollar-neutral long-top / short-bottom quantile weights, monthly.

    The long leg row-sums to +0.5 and the short leg row-sums to -0.5 on
    rebalance days — total gross = 1.0, net = 0. Requires a shortable
    market; use :func:`residual_momentum_long_weights` on no-short markets.
    """
    long_w = residual_momentum_long_weights(
        close,
        market_returns,
        form=form,
        gap=gap,
        beta_lookback=beta_lookback,
        frac=frac,
    )
    # Short leg via the ascending score (bottom quantile)
    rets = close.pct_change(fill_method=None)
    score = residual_momentum_score(
        rets, market_returns, form=form, gap=gap, beta_lookback=beta_lookback
    )
    idx = score.index
    assert isinstance(idx, pd.DatetimeIndex)
    reb = _month_start_mask(idx)
    short_w = pd.DataFrame(np.nan, index=idx, columns=score.columns)
    for i in np.flatnonzero(reb):
        s = score.iloc[i].dropna()
        if len(s) < 2:
            continue
        k = max(1, int(len(s) * frac))
        pick = s.nsmallest(k).index
        row = pd.Series(0.0, index=score.columns)
        row[pick] = 1.0 / k
        short_w.iloc[i] = row.to_numpy()
    short_w = short_w.ffill().fillna(0.0)
    return 0.5 * long_w - 0.5 * short_w


class ResidualMomentumStrategy(PortfolioStrategy):
    """Long-only residual-momentum book, deployable across all markets.

    The market benchmark is passed at construction time as a return series.
    Rebalances monthly to the top-``frac`` quantile of residual momentum,
    equal-weight. The engine handles the causal one-bar shift.

    Args:
        market_returns: daily market return series covering the full backtest
            window (e.g. SPY daily pct_change for US). Must have a
            ``DatetimeIndex`` compatible with the close panel.
        form: formation lookback (default 252 ≈ 12 months).
        gap:  skip window (default 21 ≈ 1 month, the classic 12-1 skip).
        beta_lookback: rolling window used to estimate market beta.
        frac: top-fraction to hold (default 0.2 = quintile).
    """

    name = "residual_momentum"

    def __init__(
        self,
        market_returns: pd.Series,
        *,
        form: int = 252,
        gap: int = 21,
        beta_lookback: int = 252,
        frac: float = 0.2,
    ) -> None:
        if form <= gap:
            raise ValueError(f"form={form} must exceed gap={gap}")
        if beta_lookback < 5:
            raise ValueError(f"beta_lookback must be >= 5, got {beta_lookback}")
        if not 0.0 < frac <= 1.0:
            raise ValueError(f"frac must be in (0, 1], got {frac}")
        self.market_returns = market_returns.astype(float).copy()
        self.form = int(form)
        self.gap = int(gap)
        self.beta_lookback = int(beta_lookback)
        self.frac = float(frac)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        return residual_momentum_long_weights(
            close,
            self.market_returns,
            form=self.form,
            gap=self.gap,
            beta_lookback=self.beta_lookback,
            frac=self.frac,
        )
