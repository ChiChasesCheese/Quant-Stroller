"""Cross-sectional momentum.

Economic thesis
---------------
Across a basket of assets, the winners of the last N periods tend to continue
winning over the next few periods. This is one of the most robust empirical
anomalies in finance (Jegadeesh-Titman 1993 for equities; Asness-Moskowitz-Pedersen
2013 generalized it to everything, crypto included).

In crypto specifically, the anomaly is amplified by two things:
  1. **Thematic rotation** — narratives (DeFi, L2, memes, AI tokens) ignite one
     segment of the majors at a time. A short-term ranker naturally rides it.
  2. **Retail chase** — momentum begets momentum via social attention.

Decay: crypto momentum reverses faster than equity momentum (days-to-weeks,
not months-to-year). Sweet spot in daily data is a 2-6 week lookback with a
1-2 week holding period.

Implementation details
----------------------
- **Signal**: ``ret = close.pct_change(lookback)``. At bar t, this uses
  ``close[t]`` and ``close[t-lookback]``. Both are available by end-of-day t.
  The engine shifts one more bar so we trade at t+1 (next-close fill).
  → Strictly causal. Not look-ahead.

- **Selection**: rank assets cross-sectionally by ret[t], take top K.
  Equal-weight. Assets with NaN returns (not yet listed) are excluded
  from the rank via ``rank(axis=1, numeric_only=True)`` semantics.

- **Rebalance cadence**: we rebalance every ``holding_period`` bars, not every
  bar. Daily rebalance on a 10-asset basket generates ~200 bps/year of drag
  in fees alone. Weekly rebalance (``holding_period=7``) cuts that 7x.

- **Edge cases**:
    - If fewer than K assets have valid returns at time t (early sample),
      we hold only those available, still equal-weighted among them.
    - If K > number of valid assets, cap K = valid count.

- **Not done here (left to the user)**:
    - Short the losers. Doubles gross exposure but doubles also risk. Not
      typical for crypto spot (borrowing is expensive or impossible).
    - Volatility-weighting instead of equal-weighting — natural upgrade if
      the basket has wide vol dispersion.
    - Risk-regime filter (e.g. pause when BTC 200DMA is falling). Adds a
      parameter, subtract a window of history.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from research.strategies.portfolio_base import PortfolioStrategy


class CSMomentum(PortfolioStrategy):
    name = "cs_momentum"

    def __init__(
        self,
        lookback: int = 28,
        top_k: int = 3,
        holding_period: int = 7,
        min_valid_history: int = 30,
    ) -> None:
        """
        Args:
            lookback: days used to compute return for ranking.
            top_k: number of top assets to hold each rebalance.
            holding_period: days between rebalances. Signal is recomputed
                every bar but only acted upon every ``holding_period``.
            min_valid_history: minimum days of close history required before
                an asset becomes eligible for selection (suppresses
                just-listed coins with wild first-week moves).
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if top_k < 1:
            raise ValueError(f"top_k must be >= 1, got {top_k}")
        self.lookback = int(lookback)
        self.top_k = int(top_k)
        self.holding_period = int(holding_period)
        self.min_valid_history = int(min_valid_history)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # ``pct_change(lookback)`` is strictly backward-looking: ret[t] uses
        # close[t] and close[t-lookback]. No future information.
        ret = close.pct_change(self.lookback)

        # Eligibility: asset must have ``min_valid_history`` valid closes
        # ending at (or before) t. ``count.shift(1) ≥ thresh`` is strictly
        # causal. We also require the current return to be finite.
        count = close.notna().astype(int).cumsum()
        eligible = (count >= self.min_valid_history) & ret.notna()

        # Hide ineligibles before ranking.
        ret_masked = ret.where(eligible, other=np.nan)

        # Rank across assets per bar. ``method='first'`` breaks ties
        # deterministically by column order — avoids random jitter between runs.
        ranks = ret_masked.rank(axis=1, ascending=False, method="first", numeric_only=True)

        # Select top-K. If fewer eligible than K, we hold fewer.
        chosen = (ranks <= self.top_k).astype(float)

        # Equal-weight within the chosen set. Row sum = 1 when ≥1 asset chosen,
        # else 0 (full cash).
        row_sum = chosen.sum(axis=1).replace(0, np.nan)
        w = chosen.div(row_sum, axis=0).fillna(0.0)

        # Apply holding-period gating. Weights at non-rebalance bars carry over
        # from the last rebalance. We rebalance on bars where
        # ``bar_index % holding_period == 0``. The offset is 0 (first rebalance
        # at row 0) — irrelevant for equity calc, we'll be shifted anyway.
        if self.holding_period > 1:
            rebalance_mask = np.arange(len(w)) % self.holding_period == 0
            w_gated = w.where(pd.Series(rebalance_mask, index=w.index), other=np.nan)
            w = w_gated.ffill().fillna(0.0)

        return w
