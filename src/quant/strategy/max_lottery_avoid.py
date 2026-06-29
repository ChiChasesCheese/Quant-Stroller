"""Avoid-lottery (long-only) tilt against the MAX-effect.

Bali-Cakici-Whitelaw (2011) show that stocks with the most extreme positive
daily return last month subsequently underperform — the "MAX effect" / lottery-
demand anomaly. A textbook L/S formulation (long low-MAX, short high-MAX) is
hard to execute on real US equity (high-MAX names are often the hardest to
borrow), and prior research in this repo (see ``research/cn_factors_e2e.py``)
shows that the *long* leg of low-vol family factors carries most of the
premium while the short leg fights the trend in bull markets.

This strategy expresses the anomaly as a **long-only avoidance tilt**: hold an
equal-weight basket of the *bottom* fraction of MAX (the "non-lottery" names),
dropping the rest. Compared to equal-weight on the whole basket it is a low-
turnover, easily implementable tilt that targets the half of the MAX effect
which is practically tradable.

Causality
---------
``MaxReturn`` is computed from past returns only. The portfolio engine
shifts target weights one bar before applying them, so trading at bar ``t+1``
uses information up to bar ``t``. No look-ahead.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.lottery import MaxReturn
from quant.strategy.portfolio_base import PortfolioStrategy


class MaxLotteryAvoid(PortfolioStrategy):
    """Equal-weight the bottom ``keep_frac`` of cross-sectional MAX each rebalance.

    Args:
        max_window: MAX lookback in trading days (BCW: 21).
        keep_frac: Fraction of the eligible cross-section to hold (the "non-
            lottery" tranche). 0.7 = drop the top 30% MAX names.
        holding_period: Bars between rebalances. Monthly (≈21) is the natural
            cadence for a 1-month MAX signal.
        min_valid_history: Minimum observed closes before a name is eligible.
    """

    name = "max_lottery_avoid"

    def __init__(
        self,
        max_window: int = 21,
        keep_frac: float = 0.7,
        holding_period: int = 21,
        min_valid_history: int = 60,
    ) -> None:
        if max_window < 2:
            raise ValueError(f"max_window must be >= 2, got {max_window}")
        if not 0.0 < keep_frac < 1.0:
            raise ValueError(f"keep_frac must be in (0, 1), got {keep_frac}")
        if holding_period < 1:
            raise ValueError(f"holding_period must be >= 1, got {holding_period}")
        if min_valid_history < max_window:
            raise ValueError("min_valid_history must be >= max_window")
        self.max_window = int(max_window)
        self.keep_frac = float(keep_frac)
        self.holding_period = int(holding_period)
        self.min_valid_history = int(min_valid_history)
        self._factor = MaxReturn(window=max_window)

    def _max_panel(self, close: pd.DataFrame) -> pd.DataFrame:
        # Per-column MAX over trailing window. Build via apply on the bars
        # contract so the factor stays the source of truth for the formula.
        out: dict[str, pd.Series] = {}
        for col in close.columns:
            bars = pd.DataFrame({"close": close[col].astype(float)})
            out[col] = self._factor.compute(bars)
        return pd.DataFrame(out, index=close.index, columns=close.columns)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        max_panel = self._max_panel(close)

        # Eligibility — must have enough history *and* a finite MAX today.
        count = close.notna().astype(int).cumsum()
        eligible = (count >= self.min_valid_history) & max_panel.notna()
        max_masked = max_panel.where(eligible, other=np.nan)

        # Rank cross-sectionally (ascending: low MAX = rank 1 = keep).
        ranks = max_masked.rank(axis=1, ascending=True, method="first", numeric_only=True)
        eligible_count = eligible.sum(axis=1)
        keep_n = (eligible_count * self.keep_frac).clip(lower=1).astype(int)

        # A name is "kept" iff its rank is among the bottom keep_n by MAX.
        keep_mask = ranks.le(keep_n, axis=0) & eligible

        # Equal-weight among kept names; rows with zero kept → 0 (cash).
        row_sum = keep_mask.sum(axis=1).replace(0, np.nan)
        w = keep_mask.astype(float).div(row_sum, axis=0).fillna(0.0)

        # Holding-period gating — rebalance only every ``holding_period`` bars,
        # forward-fill between. This matches the cross-sectional convention used
        # elsewhere in this repo (cs_momentum, dual_momentum_v2).
        if self.holding_period > 1:
            mask = np.arange(len(w)) % self.holding_period == 0
            w = w.where(pd.Series(mask, index=w.index), other=np.nan).ffill().fillna(0.0)
        return w
