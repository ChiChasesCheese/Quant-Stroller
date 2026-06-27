"""Cross-sectional 52-week-high momentum (George & Hwang, 2004).

Mechanism
---------
Rank a basket of stocks by their proximity to the trailing 52-week high
(``ratio = close / rolling_252d_max(high)``, see ``quant.alpha.high52w``). The
52-week high is a salient psychological **anchor**: news that pushes a price near
its high meets seller reluctance to mark it past that level, so the price
under-reacts and keeps drifting up. George & Hwang find this anchor dominates and
subsumes Jegadeesh-Titman raw-price (12-1) momentum — it is the *cleaner* proxy
because it is a level, not a path-dependent return.

Long-only tilt (this class)
---------------------------
Each rebalance, long the top-``top_k`` stocks nearest their 52-week high,
equal-weighted. This is the long leg of the GH long-short, runnable directly on
``PortfolioEngine`` (long-only, cash-shared). The market-neutral long-short spread
(long top decile / short bottom decile) is evaluated separately in the
``research/`` harness, since ``PortfolioEngine``/vectorbt here is long-only.

Causality
---------
``ratio[t]`` uses bars through ``t`` only (rolling max is backward-looking). The
engine ``shift(1)``s weights at execution, so the position decided at close ``t`` is
filled at ``t+1``. Strictly causal — mirrors ``CSMomentum``'s convention exactly.

Two ratio definitions
---------------------
- ``target_weights(close)`` — ABC entrypoint. Uses ``close / rolling_max(close)``,
  the standard closing-price 52-week high (most academic replications use it).
  Lets the strategy drop straight into ``PortfolioEngine`` (which passes a close
  panel) and into the single-asset tests.
- ``weights_from_high(high, close)`` — the spec-faithful GH signal using the
  intraday ``high`` for the rolling max. Empirically within ~1% of the close-based
  ratio for liquid large caps (the two rank near-identically); the research harness
  reports both.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.high52w import TRADING_DAYS_52W
from quant.strategy.portfolio_base import PortfolioStrategy


class High52WMomentum(PortfolioStrategy):
    name = "high52w"

    def __init__(
        self,
        window: int = TRADING_DAYS_52W,
        top_k: int = 10,
        holding_period: int = 21,
        min_valid_history: int = TRADING_DAYS_52W,
    ) -> None:
        """
        Args:
            window: trailing bars for the 52-week high (252 ≈ one trading year).
            top_k: number of top-ranked (nearest-to-high) stocks to hold.
            holding_period: bars between rebalances (21 ≈ monthly, GH's cadence).
                The signal is recomputed every bar but only acted on every
                ``holding_period`` bars to control turnover.
            min_valid_history: minimum valid closes before a name is eligible —
                a just-listed stock is trivially "at its high" on thin history,
                so we require a near-full window first.
        """
        if window < 2:
            raise ValueError(f"window must be >= 2, got {window}")
        if top_k < 1:
            raise ValueError(f"top_k must be >= 1, got {top_k}")
        if holding_period < 1:
            raise ValueError(f"holding_period must be >= 1, got {holding_period}")
        self.window = int(window)
        self.top_k = int(top_k)
        self.holding_period = int(holding_period)
        self.min_valid_history = int(min_valid_history)

    # ------------------------------------------------------------------ ratios
    def ratio_from_close(self, close: pd.DataFrame) -> pd.DataFrame:
        """Closing-price 52-week-high ratio panel (ABC default)."""
        rolling_high = close.rolling(self.window, min_periods=self.window).max()
        rolling_high = rolling_high.where(rolling_high > 0, other=np.nan)
        return close / rolling_high

    def ratio_from_high(self, high: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
        """Spec-faithful GH ratio: ``close / rolling_max(high)`` (intraday high)."""
        rolling_high = high.rolling(self.window, min_periods=self.window).max()
        rolling_high = rolling_high.where(rolling_high > 0, other=np.nan)
        return close / rolling_high

    # ------------------------------------------------------------------ weights
    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        """ABC entrypoint: long-only top-K tilt on the close-based 52wh ratio."""
        return self._weights_from_ratio(self.ratio_from_close(close), close)

    def weights_from_high(self, high: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
        """Long-only top-K tilt on the spec-faithful high-based 52wh ratio."""
        return self._weights_from_ratio(self.ratio_from_high(high, close), close)

    def _weights_from_ratio(self, ratio: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
        # Eligibility: enough valid history AND a finite ratio. ``cumsum`` of the
        # not-NaN mask is strictly causal (counts closes through t only).
        count = close.notna().astype(int).cumsum()
        eligible = (count >= self.min_valid_history) & ratio.notna()
        ratio_masked = ratio.where(eligible, other=np.nan)

        # Rank cross-sectionally; highest ratio (nearest the high) ranks first.
        ranks = ratio_masked.rank(axis=1, ascending=False, method="first", numeric_only=True)
        chosen = (ranks <= self.top_k).astype(float)

        # Equal-weight within the chosen set; full cash if none eligible.
        row_sum = chosen.sum(axis=1).replace(0, np.nan)
        w = chosen.div(row_sum, axis=0).fillna(0.0)

        # Hold for ``holding_period`` bars: only rebalance on cadence bars, carry
        # weights forward otherwise.
        if self.holding_period > 1:
            rebalance_mask = np.arange(len(w)) % self.holding_period == 0
            w = w.where(pd.Series(rebalance_mask, index=w.index), other=np.nan)
            w = w.ffill().fillna(0.0)

        return w
