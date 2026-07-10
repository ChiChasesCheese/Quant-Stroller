"""MAX / lottery-preference factor (Bali-Cakici-Whitelaw 2011).

Economic thesis
---------------
Retail investors exhibit a documented preference for lottery-like payoffs —
stocks that recently produced eye-catching single-day gains. That preference
bids the price up beyond fair value, so *ex ante* lottery-like stocks (high
MAX = high maximum single-day return over the past month) tend to underperform
their less lottery-like peers over the next month.

The canonical construction (Bali-Cakici-Whitelaw 2011 JFE, replicated widely):

    MAX_i(t) = max_{s in [t-N+1, t]} r_i(s)

where ``r_i(s)`` is stock ``i``'s daily simple return on day ``s`` and ``N=20``
(one trading month). Sort the universe cross-sectionally on MAX at the end of
each month; long the low-MAX quintile, short the high-MAX quintile, monthly
rebalance.

Why this is different from the cross-sectional factors already rejected
------------------------------------------------------------------------
The clean PIT SP500 rerun (``research/rerun_cross_sectional.py``) rejected BAB
(β), residual momentum (12-1 idiosyncratic return), and 52-week high (George-
Hwang). MAX is *not* any of those:

* BAB / low-vol: uses systematic risk (β) or full-window volatility vol. MAX
  uses only the single most extreme return in the past month — it is a tail /
  skewness proxy that empirically correlates with, but is not spanned by, β
  or vol (Bali-Cakici-Whitelaw show independent predictive power in Fama-MacBeth
  regressions after controlling for β, vol, size, book-to-market and momentum).
* Residual momentum: level of 12-1 return net of market β. Ignores extreme
  daily observations — a stock with a smooth +30% year has the same residual
  momentum as one with the same annual return delivered in a single lottery
  print.
* 52-week high: current price relative to trailing max. MAX is trailing max
  *daily return*, not trailing max *price*. A high-price-near-52w-high stock
  can have a low MAX (steady grinder), and a stock nowhere near its high can
  have a high MAX (single dramatic bounce off a bottom).

The mechanism is idiosyncratic skewness preference (Kumar 2009; Boyer-Mitton-
Vorkink 2010 show independent predictive power for ex-ante skewness), which
is why the anomaly survives after controlling for the price-based risk /
momentum factors above.

Sign convention
---------------
MAX is a *negative* predictor: high MAX → lower future returns. The Factor
here returns the raw value; downstream code (portfolio construction) inverts
the sign for long/short positioning.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


class MaxLottery(Factor):
    """Rolling maximum of daily simple returns over the past ``window`` days.

    High MAX = lottery-like recent print. Bali-Cakici-Whitelaw (2011) show
    that sorting on MAX_20 predicts underperformance of the high-MAX
    quintile over the next month, robust to controls for β, vol, size, B/M,
    and momentum.

    Args:
        window: number of *trailing* trading days over which to take the
            maximum. Bali-Cakici-Whitelaw use one calendar month ≈ 21
            trading days; robustness across 10 / 20 / 30 / 40 is standard.
        min_periods: minimum number of valid observations in the window
            before a MAX value is emitted. Defaults to ``window`` (strict).

    Notes:
        The Factor returns the raw MAX value aligned to ``bars.index``.
        First ``window - 1`` rows are NaN (window not yet filled).
        No forward peeking: ``rolling(window)`` at bar ``t`` uses bars in
        ``[t - window + 1, t]``. The trading harness applies an additional
        ``shift(1)`` when translating factor values into weights.
    """

    def __init__(self, window: int = 20, *, min_periods: int | None = None) -> None:
        if window < 2:
            raise ValueError(f"window must be >= 2, got {window}")
        self.window = int(window)
        self.min_periods = int(min_periods) if min_periods is not None else self.window
        if self.min_periods < 1 or self.min_periods > self.window:
            raise ValueError(
                f"min_periods must be in [1, window={self.window}], got {self.min_periods}"
            )
        self.name = f"max_lottery_{self.window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        close = bars["close"].astype(float)
        # Daily simple return. ``pct_change`` at t = 0 is NaN by design.
        r = close.pct_change(fill_method=None).replace([np.inf, -np.inf], np.nan)
        return r.rolling(self.window, min_periods=self.min_periods).max()


def max_lottery_ls_weights(
    bundle: dict[str, pd.DataFrame],
    *,
    lookback: int = 20,
    holding: int = 21,
    quantile: float = 0.2,
    long_short: bool = True,
) -> pd.DataFrame:
    """Cross-sectional MAX-lottery weight panel: long low-MAX, short high-MAX.

    Args:
        bundle: harness bundle. Reads ``bundle["close"]`` — a (date x ticker)
            panel of adjusted closes; NaN cells (non-member / delisted) are
            excluded from the cross-sectional ranking each day.
        lookback: window for the MAX signal (default 20 trading days ≈ 1 month).
        holding: rebalance period in trading days (default 21 ≈ monthly).
        quantile: bucket size on each side (default 0.2 → top and bottom
            quintiles). Must lie in (0, 0.5].
        long_short: if True (default) the strategy is dollar-neutral —
            +1 / n_long weight on each low-MAX name, -1 / n_short on each
            high-MAX name (per-side gross = 1, portfolio gross = 2). If
            False the strategy is long-only: the short leg is zeroed and
            only the low-MAX names are held.

    Returns:
        Weight panel aligned to ``bundle["close"].index / .columns``. Row
        gross ≈ 2 (L/S) or 1 (long-only) at rebalance bars; between
        rebalances the last rebalance weights are carried forward. NaNs are
        replaced by 0. Strictly causal — the signal at bar ``t`` reads only
        data through ``t``, and the ``run_experiment`` engine shifts one
        more bar so trades fill at ``t+1``.
    """
    if not 0.0 < quantile <= 0.5:
        raise ValueError(f"quantile must be in (0, 0.5], got {quantile}")
    if lookback < 2:
        raise ValueError(f"lookback must be >= 2, got {lookback}")
    if holding < 1:
        raise ValueError(f"holding must be >= 1, got {holding}")

    close = bundle["close"].astype(float)
    rets = close.pct_change(fill_method=None).replace([np.inf, -np.inf], np.nan)
    # MAX per-name over trailing ``lookback`` bars. NaN in ``close`` (delisted /
    # non-member) propagates to NaN in ``max_signal``, so those cells drop out
    # of the cross-sectional rank naturally.
    max_signal = rets.rolling(lookback, min_periods=lookback).max()

    # Eligibility: name must have a valid MAX at t AND a valid close at t
    # (a delisted-mid-window cell where the last close is NaN would otherwise
    # be silently held). We rank only eligible cells.
    eligible = max_signal.notna() & close.notna()
    ranked = max_signal.where(eligible)
    # ``rank(pct=True, axis=1)`` gives fractional rank in [0, 1] per row across
    # eligible names. ``method='first'`` breaks ties by column order for
    # deterministic reproducibility.
    pct_rank = ranked.rank(axis=1, pct=True, method="first")

    is_low = (pct_rank <= quantile) & eligible
    is_high = (pct_rank >= 1.0 - quantile) & eligible

    n_low = is_low.sum(axis=1).replace(0, np.nan)
    n_high = is_high.sum(axis=1).replace(0, np.nan)

    # Long low-MAX. Weights sum to +1 on the long side (or 0 on days with
    # nobody eligible in the bottom bucket).
    long_w = is_low.astype(float).div(n_low, axis=0).fillna(0.0)
    if long_short:
        short_w = is_high.astype(float).div(n_high, axis=0).fillna(0.0)
        w = long_w - short_w
    else:
        w = long_w

    # Rebalance-period gating. Between rebalance bars, weights are the last
    # rebalance's held weights (buy-and-hold within the month). We rebalance
    # on bar indices that are multiples of ``holding``.
    if holding > 1:
        # Only every ``holding``-th bar is a rebalance. Others become NaN,
        # then forward-filled from the last rebalance. Any lead-in NaN
        # (before the first rebalance) becomes 0.
        rebalance_mask = np.arange(len(w)) % holding == 0
        w = w.where(pd.Series(rebalance_mask, index=w.index)).ffill().fillna(0.0)

    return w


__all__ = ["MaxLottery", "max_lottery_ls_weights"]
