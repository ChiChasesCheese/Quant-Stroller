"""Overnight-return time-series strategy on broad-market US ETFs.

Economic thesis
---------------
The equity risk premium in US indices accrues *overnight*, not intraday
(Kelly-Clark 2011 for the DJIA; Lou-Polk-Skouras 2015 documents the
cross-sectional persistence of the overnight component; Bogousslavsky
2020 formalises the tug-of-war between overnight news flow and intraday
liquidity). This strategy asks a single time-series question on a
liquid ETF: *conditional on recent overnight-return persistence, should
we hold the close-to-open leg tomorrow?*

Signal construction
-------------------
For each bar t:

  overnight_ret_t = open_t / close_{t-1} - 1
  mom_t           = sum(overnight_ret over the last ``window`` days), shifted

The state is LONG at close_{t-1} if ``mom_{t-1} > 0``, else FLAT. Because
this vectorised research engine (``VectorEngine``) marks positions to
close-to-close, we do not literally trade the overnight leg here (that is
an execution-side detail the sampled-e2e / NautilusEngine layer handles);
instead we hold ``close_{t-1} -> close_t`` when the signal was positive
at t-1. The realised return per fold under the standard harness is thus
a *close-to-close* mirror of the overnight persistence signal -- a fair
lower bound (it also books whatever intraday-reversal drag exists).

Why this is different from what's already been tried
----------------------------------------------------
The 43-family generator sweep (2026-07-07) rolled a cross-sectional
``overnight`` factor and ranked stocks on it -- CN peaked at 0.56 and
was DSR-rejected; the US variant did not even top the leaderboard
(< 0.33). That is a **cross-sectional** framing on ~90 single names.
This strategy is a **single-name time-series** framing on major broad
ETFs (SPY / QQQ / IWM / DIA), where the anomaly's original evidence
lives (index-level), and where retail transaction costs are lowest.
Whether that mattered net-of-cost is exactly what the accompanying
research script tests.

Conventions
-----------
- All rolling stats are shifted by one bar before entry: the entry event
  at t reads ``mom`` computed only from data up to t-1. The strategy
  ABC produces booleans; the harness applies an additional causal shift
  when it turns them into weights.
- Only long / flat (single-asset). Cross-asset combination happens at
  the research-script layer via an equal-weight ETF basket.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class OvernightAnomaly(Strategy):
    """Hold close-to-close when trailing overnight-return momentum is positive.

    Args:
        window: number of days over which to sum overnight returns for the
            persistence signal. Kelly-Clark / Lou-Polk-Skouras use 20-day
            windows; robustness across 10 / 20 / 40 is tested by the
            research script.
        min_positive_frac: fraction of the last ``window`` days that must
            have positive overnight returns to fire the long signal, on top
            of ``mom > 0``. Defaults to 0.0 (any positive sum). Setting a
            higher value (e.g. 0.55) trades signal frequency for hit rate.
    """

    def __init__(self, window: int = 20, min_positive_frac: float = 0.0) -> None:
        if window < 2:
            raise ValueError(f"window must be >= 2, got {window}")
        if not 0.0 <= min_positive_frac <= 1.0:
            raise ValueError(f"min_positive_frac must be in [0, 1], got {min_positive_frac}")
        self.window = int(window)
        self.min_positive_frac = float(min_positive_frac)
        self.name = (
            f"overnight_anom_{window}"
            if min_positive_frac == 0.0
            else f"overnight_anom_{window}_p{min_positive_frac:g}"
        )

    def signals(self, bars: pd.DataFrame) -> Signal:
        open_ = bars["open"].astype(float).reset_index(drop=True)
        close = bars["close"].astype(float).reset_index(drop=True)
        overnight = open_ / close.shift(1) - 1.0
        overnight = overnight.replace([np.inf, -np.inf], np.nan)

        mom = overnight.rolling(self.window, min_periods=self.window).sum().shift(1)
        pos_state = mom > 0.0

        if self.min_positive_frac > 0.0:
            pos_frac = (
                (overnight > 0.0)
                .astype(float)
                .rolling(self.window, min_periods=self.window)
                .mean()
                .shift(1)
            )
            pos_state = pos_state & (pos_frac >= self.min_positive_frac)

        pos_state = pos_state.fillna(False).astype(bool)

        prev = pos_state.shift(1, fill_value=False)
        entries = pos_state & (~prev)
        exits = (~pos_state) & prev

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
