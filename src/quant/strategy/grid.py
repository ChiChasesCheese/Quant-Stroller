"""Modern geometric grid strategy.

A textbook grid places equidistant buy/sell orders and scalps the spread. That
works in sideways markets but bleeds through strong trends. This implementation
adds the two 2026-standard twists that actually matter on crypto:

  1. **Geometric (percentage) spacing** — levels sit uniformly in log-space, so
     a 10% move down between L_0=100 and L_1=90 spans the same "grid distance"
     as 100→110 up. Arithmetic grids misbehave on assets like SOL that swing
     1.79 → 261 across the sample.

  2. **EMA trend filter** — when close < EMA(trend_period), halve (or zero)
     the target position. Stops the grid from catching a falling knife all
     the way down. Disable with ``trend_filter=False`` for a pure grid.

Boundary behavior:
  - price ≤ lower: target = full (buy the deepest dip)
  - price ≥ upper: target = 0 (cap drawdown on blow-off tops)

The strategy exposes ``target_shares(bars, cash)`` (a multi-tier target) as well as
discrete ``signals()``; run it through a canonical engine via ``engine_for``.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
import pandas as pd

from quant.strategy.base import Signal, Strategy


class GridStrategy(Strategy):
    name = "grid"

    def __init__(
        self,
        lower: float,
        upper: float,
        num_grids: int = 20,
        trend_filter: bool = True,
        trend_period: int = 200,
        below_trend_scale: float = 0.5,
    ) -> None:
        if lower <= 0 or upper <= lower:
            raise ValueError(f"require 0 < lower < upper, got {lower=}, {upper=}")
        if num_grids < 2:
            raise ValueError(f"num_grids must be >= 2, got {num_grids}")
        self.lower = float(lower)
        self.upper = float(upper)
        self.num_grids = int(num_grids)
        self.trend_filter = bool(trend_filter)
        self.trend_period = int(trend_period)
        self.below_trend_scale = float(below_trend_scale)

    def levels(self) -> npt.NDArray[np.float64]:
        """Geometric levels from lower to upper inclusive, length = num_grids + 1."""
        return np.geomspace(self.lower, self.upper, self.num_grids + 1)

    def _grids_held(self, close: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        """How many grid 'slots' are held at each bar, in [0, num_grids]."""
        levels = self.levels()
        idx = np.searchsorted(levels, close, side="right") - 1
        idx = np.clip(idx, 0, self.num_grids)
        held = self.num_grids - idx
        held[close >= self.upper] = 0
        held[close <= self.lower] = self.num_grids
        return held.astype(float)

    def target_shares(self, bars: pd.DataFrame, cash: float) -> pd.Series:
        close = bars["close"].to_numpy(dtype=float)
        held = self._grids_held(close)

        if self.trend_filter:
            ema = pd.Series(close).ewm(span=self.trend_period, adjust=False).mean().to_numpy()
            scale = np.where(close < ema, self.below_trend_scale, 1.0)
            held = held * scale

        usdt_per_grid = cash / self.num_grids
        target_usdt = held * usdt_per_grid
        target_shares = target_usdt / close
        return pd.Series(target_shares, index=pd.Index(bars["ts"].to_numpy(), name="ts"))

    def signals(self, bars: pd.DataFrame) -> Signal:
        """Boolean projection — long when any grid is held, flat otherwise.

        Loses the multi-tier nature of a grid (use ``target_shares`` for the graded
        position). Provided for Strategy ABC compliance / running through an engine.
        """
        tgt = self.target_shares(bars, cash=1.0)
        long = tgt > 0
        entries = long & ~long.shift(1, fill_value=False)
        exits = ~long & long.shift(1, fill_value=False)
        return Signal(
            long_entries=entries.reset_index(drop=True), long_exits=exits.reset_index(drop=True)
        )
