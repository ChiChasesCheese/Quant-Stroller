"""Duration/real-yield timing sleeve — apply BondCarryTrendFactor to a basket.

Position rule (per asset, independently)
----------------------------------------
Long the asset when the shared term-premium regime is ON (yield curve slope
above threshold) AND the asset's own trend is up (close > SMA(w)). Cash
otherwise. Weights are equal across currently-long assets; if none are active,
the sleeve is 100% cash.

This is a *sleeve*, not a broad-basket alpha: it makes one economic bet — that
duration/real-yield exposure earns a positive term premium when the market pays
for it AND price action confirms. The natural basket is {TLT, GLD}: TLT is pure
Treasury duration; GLD proxies real-yield / inflation via a different channel
(a real-yield decline lifts both, but 2022 hit TLT much harder because the Fed
was hiking nominal rates faster than inflation).

Why the trend confirmation is not redundant with the slope filter
------------------------------------------------------------------
A steep curve says "term premium is positive today". A trend filter says
"the market has not yet priced in a reversal". They diverge exactly when the
Fed is hiking hard enough to break duration prices even from a still-steep
curve — the 2022 pathology. The conjunctive rule sidesteps this by requiring
both to align; it accepts more chop in low-conviction periods in exchange for
avoiding the tail of curve-carry-into-a-hiking-cycle drawdowns.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class BondCarryTrend(PortfolioStrategy):
    """Long duration/real-yield basket when curve slope + trend both confirm.

    See :class:`quant.alpha.bond_carry_trend.BondCarryTrendFactor` for the
    per-asset signal derivation; this class handles the multi-asset weighting.
    """

    name = "bond_carry_trend"

    def __init__(
        self,
        yield_spread: pd.Series,
        slope_threshold: float = 0.0,
        trend_window: int = 200,
    ) -> None:
        """
        Args:
            yield_spread: 10y-3m Treasury yield spread in percentage points,
                indexed by UTC timestamp. Passed through to the per-asset
                factor computation. Reindexed with ``ffill`` onto the close
                panel (business-day yield data survives weekend bars).
            slope_threshold: minimum spread (percentage points) to consider
                the term premium meaningfully positive. Default 0 = any
                upward slope. Sensitivity: 0 / 0.25 / 0.5 for parameter
                stability testing.
            trend_window: SMA window for the price-trend filter. Default 200
                is the Wall-Street standard; sensitivity: 150 / 200 / 250.
        """
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        if not isinstance(yield_spread, pd.Series):
            raise TypeError(f"yield_spread must be pd.Series, got {type(yield_spread)}")
        self.yield_spread = yield_spread.sort_index()
        self.slope_threshold = float(slope_threshold)
        self.trend_window = int(trend_window)
        self.name = f"bond_carry_trend_t{trend_window}_th{slope_threshold:g}"

    def _aligned_spread(self, close: pd.DataFrame) -> pd.Series:
        """Broadcast the (possibly sparse) yield spread onto the close index."""
        if not isinstance(close.index, pd.DatetimeIndex):
            # Non-datetime index (e.g., synthetic tests). Return NaN and let
            # the caller mask; keeps the class usable outside real data.
            return pd.Series(np.nan, index=close.index, dtype=float)
        return self.yield_spread.reindex(close.index, method="ffill")

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # Per-asset trend regime (causally shifted).
        sma = close.rolling(self.trend_window).mean().shift(1)
        trend_ok = (close > sma) & sma.notna()

        # Shared term-premium regime (causally shifted).
        spread = self._aligned_spread(close).shift(1)
        spread_ok = spread > self.slope_threshold

        # Conjunctive per-asset regime. spread_ok is a Series; broadcast it
        # across asset columns via ``mul``/``and_`` requires proper alignment.
        active = trend_ok.mul(spread_ok.astype(float), axis=0).fillna(0.0) > 0.5

        # Equal-weight across currently-active assets. When none are active,
        # weights are all zero (100% cash — no forced allocation).
        row_active_count = active.sum(axis=1)
        weights = active.astype(float).div(row_active_count.replace(0, np.nan), axis=0).fillna(0.0)
        return weights
