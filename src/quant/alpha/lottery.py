"""Lottery-demand factors.

Bali, Cakici & Whitelaw (2011) — "Maxing Out: Stocks as Lotteries and the
Cross-Section of Expected Returns" — document that stocks with the most extreme
positive daily return over the past month *underperform* on average. The proposed
mechanism is *lottery preference*: retail investors overweight stocks with recent
right-tail outcomes, pushing prices above fundamentals; the subsequent reversal
delivers a negative MAX premium. The effect survives controls for size,
book-to-market, momentum, short-term reversal, and idiosyncratic volatility,
and has been replicated internationally.

This module supplies the MAX factor used by ``quant.strategy.max_lottery_avoid``.
"""

from __future__ import annotations

import pandas as pd

from quant.alpha.base import Factor


class MaxReturn(Factor):
    """MAX = max of trailing daily returns over a rolling window.

    At bar ``t``, ``MAX[t]`` uses ``r[t-window+1], ..., r[t]`` where
    ``r[i] = close[i] / close[i-1] - 1``. Strictly backward-looking; the
    harness adds one further shift before trading, so end-to-end usage is
    causal.

    Notes
    -----
    - BCW 2011 use simple daily returns and a 21-trading-day (1 month) window.
      We default to ``window=21``.
    - The factor is *high-bad*: high MAX = recent lottery-like spike → expect
      negative subsequent return. Strategies multiply by -1 (or rank ascending)
      to turn it into an alpha signal.
    """

    def __init__(self, window: int = 21) -> None:
        if window < 2:
            raise ValueError(f"window must be >= 2, got {window}")
        self.window = int(window)
        self.name = f"max_return_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        ret = bars["close"].astype(float).pct_change(fill_method=None)
        return ret.rolling(self.window).max()
