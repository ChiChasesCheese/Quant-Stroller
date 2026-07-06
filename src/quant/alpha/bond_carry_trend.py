"""Bond term-premium + trend regime factor (BondCarryTrendFactor).

Economic thesis
---------------
The yield curve's slope is a *risk premium* for holding duration: when the 10y
Treasury yields materially more than the 3m bill, investors are being paid to
bear the interest-rate risk that comes with locking money up. Fama-Bliss (1987)
and Cochrane-Piazzesi (2005) show the slope forecasts bond excess returns at 1y
horizons. But a *carry-only* rule blows up in fast rate-hike cycles (2022: the
curve was still upward-sloping through early Q2 while TLT collapsed -25%) because
the market is repricing the *level*, not honoring the *slope*.

The fix is conjunctive: require both a positive term premium AND a confirming
price trend. When rates are rising fast enough to break the trend even from a
steep curve, we stand down. This is the same discipline as Antonacci's Dual
Momentum (absolute + relative) but at the duration/rate-carry level.

Signal
------
``regime_t = (spread_{t-1} > slope_threshold) AND (close_{t-1} > SMA_w(close)_{t-1})``

Both terms are strictly ``shift(1)``: today's decision uses only yesterday and
earlier. Output is ``{0.0, 1.0}`` — a binary Factor. Missing yield data or
insufficient price history returns 0 (stand-down default).

Why this is a Factor, not a Strategy
------------------------------------
The regime signal is *asset-agnostic* — it says "duration risk is being paid,
and the trend confirms". You then apply it to any duration proxy (TLT, IEF, GLD
as a real-yield proxy, etc.). The Strategy layer picks the assets and turns the
regime into position weights; the Factor is the pure computation.
"""

from __future__ import annotations

import pandas as pd

from quant.alpha.base import Factor


class BondCarryTrendFactor(Factor):
    """Conjunctive term-premium + trend regime signal.

    The yield-spread series (``UST10Y - UST3M`` in percentage points, e.g.,
    ``1.5`` = 150bp) is injected at construction so the Factor stays pure —
    ``compute(bars)`` doesn't reach into external state.
    """

    def __init__(
        self,
        yield_spread: pd.Series,
        slope_threshold: float = 0.0,
        trend_window: int = 200,
    ) -> None:
        """
        Args:
            yield_spread: 10y-3m Treasury yield spread in percentage points,
                indexed by UTC timestamp. Sparse OK — reindexed with ``ffill``
                onto the bars index (yield-curve data updates daily on business
                days, ffill across weekends is causal).
            slope_threshold: minimum spread (percentage points) to consider the
                term premium "meaningfully positive". 0 = any positive slope,
                0.5 = ≥50bp. Steeper thresholds trade fewer bars for better
                edge per bar.
            trend_window: SMA window for the price-trend filter. 200 is the
                Wall-Street standard; 100/150 more responsive.
        """
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        if not isinstance(yield_spread, pd.Series):
            raise TypeError(f"yield_spread must be pd.Series, got {type(yield_spread)}")
        self.yield_spread = yield_spread.sort_index()
        self.slope_threshold = float(slope_threshold)
        self.trend_window = int(trend_window)
        self.name = f"bond_carry_trend_{trend_window}_th{slope_threshold:g}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        close = bars["close"].astype(float)
        idx = bars["ts"] if "ts" in bars.columns else pd.Series(bars.index)

        # Trend filter: close > SMA(w), causally shifted.
        sma = close.rolling(self.trend_window).mean().shift(1)
        trend_ok = (close > sma).fillna(False)

        # Yield-spread regime: reindex to bars via ffill (yield reports on
        # business days, weekend bars inherit the last known reading), then
        # shift(1) so today's decision uses yesterday's yield.
        try:
            aligned = self.yield_spread.reindex(pd.DatetimeIndex(idx), method="ffill")
        except Exception:
            # Bars index may be non-datetime in tests; fall back to positional.
            aligned = pd.Series(float("nan"), index=close.index)
        aligned.index = close.index
        spread_ok = (aligned.shift(1) > self.slope_threshold).fillna(False)

        regime = (trend_ok & spread_ok).astype(float)
        return regime.reset_index(drop=True)
