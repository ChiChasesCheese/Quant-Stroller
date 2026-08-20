"""Donchian-channel trend following for BTC / ETH (and similar majors).

Economic thesis
---------------
Time-series momentum: an asset that broke to a new N-day high is more likely
to keep rising than fall. Asness-Moskowitz-Pedersen "Time Series Momentum"
(2012) is the canonical reference; the effect is documented across four
centuries and a dozen asset classes. Bitcoin is no exception — its fat-tail
return distribution is actually *friendlier* to TSM than equity indices
because losses cluster in avoidable regime shifts (bear markets) that the
trend filter sidesteps.

Classic Turtle rule (Dennis/Eckhardt, 1980s):
  - Enter long when close breaks above 20-day high.
  - Exit when close breaks below 10-day low.
  - Pyramid / no-pyramid variants exist; we stay flat-or-long (single entry).

Why this survives, where mean-reversion dies:
  - A momentum breakout risks ``tight_stop`` in exchange for ``unbounded_upside``.
    Expected value stays positive even at <50% win rate, because the losers
    are small and the winners are huge (fat-tail friendly).
  - Mean reversion does the opposite: many small wins, occasional catastrophic
    loss. In a fat-tail asset that's a bad trade to be on the wrong side of.

Implementation details
----------------------
- **Entry / exit**: Donchian channels. ``close > rolling_max(entry).shift(1)``
  is True the first day close exceeds the prior-N-day high. The ``shift(1)``
  is mandatory: without it, today's close is in its own rolling max and the
  signal would be impossible to ever trigger cleanly.

- **State machine**: Donchian signals are "events", not "desired states", so
  we convert them with a scan: position flips to 1 on entry event, to 0 on
  exit event. Implemented vectorized with ``ffill`` of a sparse ±1 series.

- **Sizing**: when long, the strategy can hold multiple assets simultaneously.
  We equal-weight the currently-long set (so holding BTC only = 100% BTC;
  holding BTC+ETH = 50% each; holding none = 100% cash).

- **Regime filter (optional)**: when ``regime_filter`` is True, we only enter
  new longs if price > ``trend_period``-day EMA. This suppresses whipsaws in
  chop markets. Classic TSM filter.

- **Position vs signal**: the state is computed on a per-column basis. BTC and
  ETH are independent signals — one can be long while the other is flat.

- **What's not here**:
    - Volatility-adjusted position sizing (smaller size in higher-vol regimes).
    - ATR-based stops. Donchian exits act as an implicit stop.
    - Stop-loss hard floor. Would require intra-bar execution, which daily
      data doesn't support without look-ahead assumptions.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from research.strategies.portfolio_base import PortfolioStrategy


class TrendFollowing(PortfolioStrategy):
    name = "trend_following"

    def __init__(
        self,
        entry_lookback: int = 20,
        exit_lookback: int = 10,
        regime_filter: bool = True,
        trend_period: int = 100,
    ) -> None:
        """
        Args:
            entry_lookback: enter long on break above this many-day high.
            exit_lookback: exit on break below this many-day low. Must be
                < entry_lookback for the system to have directional bias
                (otherwise entry and exit are symmetric and whipsaw).
            regime_filter: require close > EMA(trend_period) for new entries.
            trend_period: EMA span for regime filter.
        """
        if entry_lookback <= exit_lookback:
            raise ValueError(
                f"entry_lookback ({entry_lookback}) must be > exit_lookback "
                f"({exit_lookback}) for directional bias"
            )
        self.entry_lookback = int(entry_lookback)
        self.exit_lookback = int(exit_lookback)
        self.regime_filter = bool(regime_filter)
        self.trend_period = int(trend_period)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # Donchian boundaries, shifted by 1 so today's close is NOT in the
        # rolling window being compared against. Strictly causal.
        roll_hi = close.rolling(self.entry_lookback).max().shift(1)
        roll_lo = close.rolling(self.exit_lookback).min().shift(1)

        entry_event = close > roll_hi
        exit_event = close < roll_lo

        if self.regime_filter:
            ema = close.ewm(span=self.trend_period, adjust=False).mean().shift(1)
            # Only allow entries above the regime line. Exits still fire
            # regardless — we want to get out of a dying trend even if we'd
            # have been blocked from re-entering.
            entry_event = entry_event & (close > ema)

        # Convert events to state. Initialize sparse with +1 on entry, -1 on
        # exit, then ffill. The magic: entry on a day that already has a
        # later exit in the same bar is impossible (signals are mutex per
        # bar because close can't be both > high and < low), so we just
        # pick an arbitrary priority for conflict.
        state_events = pd.DataFrame(np.nan, index=close.index, columns=close.columns)
        state_events = state_events.mask(entry_event, 1.0)
        state_events = state_events.mask(exit_event, 0.0)
        # Forward fill: today's state = most recent event. Before any event,
        # position is 0 (flat).
        position = state_events.ffill().fillna(0.0)

        # Equal-weight across currently-long assets. If no assets are long,
        # weights are all zero (100% cash).
        row_sum = position.sum(axis=1).replace(0, np.nan)
        weights = position.div(row_sum, axis=0).fillna(0.0)
        return weights
