"""52-week-high proximity factor (George & Hwang, 2004).

Economic thesis
---------------
George & Hwang (*The 52-Week High and Momentum Investing*, J. Finance 2004) show
that a stock's nearness to its trailing 52-week high predicts the cross-section of
future returns *better* than Jegadeesh-Titman raw-price momentum. The 52-week high
acts as a psychological **anchor**: when good news pushes a price toward its
trailing high, investors are reluctant to bid it past that salient reference level,
so the price under-reacts and keeps drifting up afterward (and symmetrically for
stocks far below their high). The anchor is a level, not a return — which is why GH
argue it is a *cleaner* momentum proxy than a 12-1 return that mixes the path.

Signal
------
    ratio[t] = close[t] / max(high[t-window+1 .. t])

``ratio`` lives in ``(0, 1]``; 1.0 means the stock closed at its own trailing high.
High ratio = near the high (the GH winners). The rolling max is taken over ``high``
(the most faithful reading of "52-week high"), and is strictly backward-looking:
``ratio[t]`` uses only bars up to and including ``t``. The portfolio engine adds one
further ``shift(1)`` at execution, so trading is causal (decided at close ``t``,
filled at ``t+1``).

This is the single-series Factor. The cross-sectional ranking lives in
``quant.strategy.high52w.High52WMomentum``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor

TRADING_DAYS_52W = 252


class High52WRatio(Factor):
    """Proximity of close to its trailing ``window``-bar high, in ``(0, 1]``."""

    def __init__(self, window: int = TRADING_DAYS_52W, min_periods: int | None = None) -> None:
        if window < 2:
            raise ValueError(f"window must be >= 2, got {window}")
        self.window = int(window)
        # Require a near-full window so an asset isn't ranked "at its high" on its
        # first few thin bars (a just-listed name is trivially at its own high).
        self.min_periods = int(min_periods) if min_periods is not None else self.window
        self.name = f"high52w_ratio_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        close = bars["close"].astype(float)
        high = bars["high"].astype(float)
        rolling_high = high.rolling(self.window, min_periods=self.min_periods).max()
        # Guard against zero/negative (degenerate data): NaN, not inf.
        rolling_high = rolling_high.where(rolling_high > 0, other=np.nan)
        return close / rolling_high
