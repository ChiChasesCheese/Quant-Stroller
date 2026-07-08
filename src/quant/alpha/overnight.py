"""Overnight vs. intraday return decomposition.

Each daily bar splits into two disjoint sessions:

- **Overnight**: prior close → today's open (institutional / after-hours flow).
- **Intraday**: today's open → today's close (retail / attention-driven flow).

Lou, Polk & Skouras (2019 JFE, "A tug of war: Overnight versus intraday
expected returns") document that these two components have OPPOSITE
cross-sectional predictive signs: recent overnight returns *persist* while
recent intraday returns *reverse*. The two investor bases have different
information, holding horizons, and even different biases about the same
name. The disagreement makes the *spread* a stronger signal than either
component alone.

The factors below are pure primitives — one column per session, no ranking,
no smoothing — because different strategies (long-only, cross-sectional,
combined with quality/vol) will consume them differently. Rolling sums and
z-scores are the caller's job.

Causality
---------
Both factors are strictly backward-looking at bar t:

- ``OvernightReturn`` at t uses ``open[t]`` and ``close[t-1]``; both known
  at the close of session t. The ``VectorEngine`` shifts weights by one bar
  before pricing, so an overnight signal computed today books trades at the
  next close — never at today's open.
- ``IntradayReturn`` at t uses ``open[t]`` and ``close[t]``; likewise known
  at the close of t.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


class OvernightReturn(Factor):
    """Bar-t overnight return: ``open[t] / close[t-1] - 1``.

    Emits NaN when the prior close is missing or non-positive (a listing gap
    or a delisting) so the cross-sectional ranker treats the name as absent
    rather than punching a synthetic zero into the panel.
    """

    def __init__(self) -> None:
        self.name = "overnight_return"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        prev_close = bars["close"].shift(1)
        ret = bars["open"] / prev_close - 1.0
        ret = ret.where(prev_close > 0)
        return ret.replace([np.inf, -np.inf], np.nan)


class IntradayReturn(Factor):
    """Bar-t intraday return: ``close[t] / open[t] - 1``.

    Emits NaN when the open is missing or non-positive.
    """

    def __init__(self) -> None:
        self.name = "intraday_return"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        open_p = bars["open"]
        ret = bars["close"] / open_p - 1.0
        ret = ret.where(open_p > 0)
        return ret.replace([np.inf, -np.inf], np.nan)
