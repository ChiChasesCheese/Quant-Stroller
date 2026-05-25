"""Market-neutral pairs trading on a cointegration spread.

Where every other strategy in this repo is *directional and long-biased*
(SMA crossover, Donchian trend following, cross-sectional / dual momentum,
risk parity, regime, grid, and the single-asset BBReversion), this one is
**market-neutral**. It does not bet on either asset going up. It bets that
the *spread* between two cointegrated assets — the Engle-Granger residual
``log(P_y) - (alpha + beta*log(P_x))`` — reverts to its long-run mean. When
the spread is stretched cheap (z far below 0) it goes long the spread
(long ``y``, short ``beta`` units of ``x``); when stretched rich (z far above
0) it goes short the spread. Because the two legs move together with the
market, the net dollar and beta exposure is ~0, so the P&L comes from
relative value, not market direction.

Relation to BBReversion (explicitly *not* a variant)
----------------------------------------------------
BBReversion is single-asset, long-only, and conditions on a trend filter to
decide *when* dip-buying a price is safe. PairsTrading is two-asset, long
*and* short, and conditions on *cointegration* (a relationship between two
prices). The shared vocabulary — "z-score", "reversion" — hides a different
risk model: BBReversion carries full market beta; PairsTrading carries none.
Its diversification value is structural, not incidental.

Interface
---------
The single-asset ``Strategy`` ABC hands ``signals`` one bars frame, so this
class consumes the **spread** in that frame's ``close`` column. Build the
spread with :func:`quant.alpha.cointegration.spread` from two log-price
series (estimating ``(alpha, beta)`` causally on a training window — never
in-sample). ``open/high/low/volume`` are ignored. :meth:`target_position`
exposes the +1/0/-1 spread position directly for the dollar-neutral
two-leg backtester in ``research/pairs_trading_backtest.py``; :meth:`signals`
re-expresses the same state machine as the ABC's entry/exit booleans.

Trade logic (z = trailing z-score of the spread)
------------------------------------------------
  - flat → long spread   when ``z <= -entry_z``
  - flat → short spread  when ``z >= +entry_z``
  - long spread → flat   when ``z >= -exit_z`` (reverted toward the mean)
  - short spread → flat  when ``z <= +exit_z``
  - optional hard stop: bail if the spread diverges past ``stop_z`` against
    the position (a broken cointegration relationship, not a trade).

All transitions are evaluated on information available at the close of bar
``t``; the backtest executes the resulting position on bar ``t+1``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.cointegration import rolling_zscore
from quant.strategy.base import Signal, Strategy


class PairsTradingStrategy(Strategy):
    """Long/short mean reversion on a cointegration spread (dollar-neutral)."""

    def __init__(
        self,
        lookback: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float | None = 4.0,
    ) -> None:
        """
        Args:
            lookback: trailing window for the spread z-score.
            entry_z: |z| at which to open a position. Larger = more selective,
                fewer but higher-conviction trades.
            exit_z: |z| at which to close back toward the mean. Must be smaller
                than ``entry_z`` so the band has hysteresis (enter wide, exit
                near the mean); ``exit_z = 0`` exits exactly at the mean.
            stop_z: |z| at which to abandon a position that keeps diverging
                (cointegration likely broke). ``None`` disables the stop.
                Must exceed ``entry_z`` when set.
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be < entry_z ({entry_z})")
        if stop_z is not None and stop_z <= entry_z:
            raise ValueError(f"stop_z ({stop_z}) must be > entry_z ({entry_z})")
        self.lookback = int(lookback)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = None if stop_z is None else float(stop_z)
        stop_tag = "none" if stop_z is None else f"{stop_z:g}"
        self.name = f"pairs_{lookback}_{entry_z:g}_{exit_z:g}_s{stop_tag}"

    def _positions_from_z(self, z: pd.Series) -> pd.Series:
        """State machine mapping the z-score path to a +1/0/-1 spread position.

        Path-dependent (today's exit resets the band that governs tomorrow), so
        it is a single O(n) forward scan. A NaN z (warmup or a flat window with
        zero std) forces flat — we never act without a defined deviation.
        """
        arr = z.to_numpy(dtype=float)
        out = np.zeros(len(arr), dtype=np.int8)
        cur = 0
        for t in range(len(arr)):
            zt = arr[t]
            if np.isnan(zt):
                cur = 0
                out[t] = cur
                continue
            if cur == 0:
                if zt <= -self.entry_z:
                    cur = 1
                elif zt >= self.entry_z:
                    cur = -1
            elif cur == 1:
                if zt >= -self.exit_z or (self.stop_z is not None and zt <= -self.stop_z):
                    cur = 0
            else:  # cur == -1
                if zt <= self.exit_z or (self.stop_z is not None and zt >= self.stop_z):
                    cur = 0
            out[t] = cur
        return pd.Series(out, index=z.index, dtype=np.int8)

    def target_position(self, bars: pd.DataFrame) -> pd.Series:
        """+1/0/-1 desired spread position at each bar (decided at that close).

        ``bars['close']`` must be the cointegration spread. The result is an
        ``int8`` Series aligned to ``bars`` (positional 0..n-1 index).
        """
        spread = bars["close"].astype(float).reset_index(drop=True)
        z = rolling_zscore(spread, self.lookback)
        return self._positions_from_z(z)

    def signals(self, bars: pd.DataFrame) -> Signal:
        pos = self.target_position(bars)
        prev = pos.shift(1, fill_value=0)
        long_entries = (pos == 1) & (prev != 1)
        long_exits = (prev == 1) & (pos != 1)
        short_entries = (pos == -1) & (prev != -1)
        short_exits = (prev == -1) & (pos != -1)
        return Signal(
            long_entries=long_entries.astype(bool).reset_index(drop=True),
            long_exits=long_exits.astype(bool).reset_index(drop=True),
            short_entries=short_entries.astype(bool).reset_index(drop=True),
            short_exits=short_exits.astype(bool).reset_index(drop=True),
        )
