"""Bollinger-band mean reversion with a long-term trend filter.

Economic thesis
---------------
Markets oscillate around a moving anchor. After a sharp drop *inside an
uptrend*, prices tend to bounce back toward the anchor. After a sharp rally
*inside a downtrend*, they fade. The trick — and the reason naive mean
reversion bleeds money — is regime conditioning: dip-buying is profitable
in bull regimes and disastrous in bear ones. Pairs of references:

  - Connors & Alvarez, "Short Term Trading Strategies That Work" (2009),
    documents that buying short-term oversold ETFs above their 200-day SMA
    has a positive expectancy across decades, while doing the same below
    the 200-DMA gives back the gains.
  - Lo & MacKinlay (1990), "When are Contrarian Profits Due to Stock
    Market Overreaction?" — short-horizon reversal as a robust statistical
    feature, distinct from momentum which lives at 3-12 month horizons.
  - Bouchaud-Farmer-Lillo (2009) on order-book impact: brief liquidity
    shocks decay; the bigger the relative move, the larger the expected
    decay, conditional on the macro regime not flipping.

Why this is a complement, not a substitute, to momentum
-------------------------------------------------------
The repository already ships SMA crossover, Donchian trend-following,
cross-sectional momentum, dual momentum, and risk parity — all
*procyclical* (they make money when trends persist and bleed in chop).
A regime-conditioned mean-reversion strategy mechanically does the
opposite: it earns its keep when prices *snap back* after extension —
which is precisely when momentum strategies whipsaw. Their equity-curve
correlations are almost mechanically low, so even a modest stand-alone
Sharpe earns its slot via diversification.

Signal construction
-------------------
Indicators (all rolling, all causal):

  - Bollinger lower band  L_t = SMA_w(close)_t - k * std_w(close)_t
  - Bollinger middle band M_t = SMA_w(close)_t
  - Trend filter          T_t = SMA_trend(close)_t

Entry / exit *events* (boolean series aligned with bars):

  - long_entry_t = (close_t <  L_{t-1}) AND (close_t > T_{t-1})
  - long_exit_t  = (close_t >= M_{t-1}) OR  (held_for_max_hold_bars)

The ``shift(1)`` on the bands and trend SMA is mandatory: today's close
must not be inside the rolling window it is being compared to. Without
it, an unusually large move silently helps push the band toward itself
and hides true breaches. (This is the same shift discipline applied in
``trend_following.py``.)

Position state
--------------
Donchian-style: the entry/exit booleans are *events*, not desired states.
We translate them to a long/flat state with a vectorized scan:

      state[t]  = 1 if entry_event[t]
                  0 if exit_event[t]
                  ffill otherwise (carry the previous state)

Conflict resolution: if both events fire on the same bar (rare; requires
close < lower_{t-1} ∧ close ≥ middle_{t-1} which is impossible because
lower < middle), entry wins.

Max-hold guard
--------------
Pure Bollinger reversion can sit in a slow-bleed position for weeks if the
mean keeps drifting down beneath the entry. We add a hard ``max_hold``
exit: positions older than ``max_hold`` bars are flushed regardless of the
mean-band condition. Setting ``max_hold = 0`` disables this guard. This
turns the strategy from a pure indicator-driven system into a hybrid
indicator + time-stop, which is standard in Connors-style implementations
and substantially reduces tail-risk on regime flips.

What is intentionally *not* here
--------------------------------
- Volatility-scaled position sizing. The single-asset ``Strategy`` ABC is
  binary (long/flat). For vol scaling, wrap with ``apply_vol_target``
  from ``regime.py`` at the portfolio level.
- ATR-based stops. Daily bars don't have intra-bar precision; a percentage
  band breach combined with the time-stop is a strictly causal proxy.
- Shorting the upper band. Asymmetric: spot crypto and equity portfolios
  rarely short, and the upper-band fade has a much weaker historical
  edge than the lower-band buy. Adding it would double gross exposure
  without doubling risk-adjusted return.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class BBReversion(Strategy):
    """Buy lower-band breaches above the long-term trend; mean-revert exit."""

    def __init__(
        self,
        bb_window: int = 20,
        bb_num_std: float = 2.0,
        trend_window: int = 200,
        max_hold: int = 10,
        use_trend_filter: bool = True,
    ) -> None:
        """
        Args:
            bb_window: rolling window for the Bollinger SMA and stdev.
            bb_num_std: number of stdevs for upper/lower band offsets.
            trend_window: rolling window of the long-term SMA trend filter.
                Larger = more conservative, fewer entries during downtrends.
                Set ``use_trend_filter=False`` to disable entirely (don't
                make this a tunable knob; the on/off is a design decision).
            max_hold: maximum bars a long position may be held before forced
                exit. ``0`` disables the time stop. Connors / Alvarez classic
                values are 5-10 for daily data.
            use_trend_filter: gate entries on close > SMA(trend_window).
                When False, the strategy is the naive Bollinger reversion
                — exposed here only for ablation testing, never as a
                running configuration on real money.
        """
        if bb_window < 2:
            raise ValueError(f"bb_window must be >= 2, got {bb_window}")
        if bb_num_std <= 0:
            raise ValueError(f"bb_num_std must be > 0, got {bb_num_std}")
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.bb_window = int(bb_window)
        self.bb_num_std = float(bb_num_std)
        self.trend_window = int(trend_window)
        self.max_hold = int(max_hold)
        self.use_trend_filter = bool(use_trend_filter)
        self.name = (
            f"bb_rev_{bb_window}_{bb_num_std:g}_t{trend_window}_h{max_hold}"
            if use_trend_filter
            else f"bb_rev_{bb_window}_{bb_num_std:g}_h{max_hold}_NOFILTER"
        )

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)
        n = len(close)

        # ---- Bollinger bands, causally shifted ----
        ma = close.rolling(self.bb_window).mean()
        sd = close.rolling(self.bb_window).std(ddof=0)
        lower = (ma - self.bb_num_std * sd).shift(1)
        middle = ma.shift(1)

        # ---- Trend filter (causal) ----
        if self.use_trend_filter:
            trend = close.rolling(self.trend_window).mean().shift(1)
            in_uptrend = (close > trend).fillna(False)
        else:
            in_uptrend = pd.Series(True, index=close.index)

        # ---- Indicator-based events ----
        entry_event = (close < lower).fillna(False) & in_uptrend
        # Reversion exit: price has reclaimed the centre line.
        exit_indicator = (close >= middle).fillna(False)

        # ---- State machine: convert events into a long/flat state.
        # Vectorized ffill of a sparse 0/1 series. Entry has priority over
        # exit if both fire (impossible by band geometry, but be safe).
        state_events = pd.Series(np.nan, index=close.index, dtype=float)
        state_events = state_events.mask(exit_indicator, 0.0)
        state_events = state_events.mask(entry_event, 1.0)
        state_no_timeout = state_events.ffill().fillna(0.0)

        # ---- Apply the time-stop. Walk forward once; this is O(n) and the
        # *only* non-vectorized bit. We can't avoid the loop because the
        # max-hold reset is path-dependent (the exit at t resets the
        # holding-clock used at t+1). Numpy buffer keeps it tight.
        if self.max_hold > 0:
            state_arr = state_no_timeout.to_numpy()
            held_bars = 0
            for t in range(n):
                if state_arr[t] >= 0.5:
                    held_bars += 1
                    if held_bars > self.max_hold:
                        state_arr[t] = 0.0
                        held_bars = 0
                else:
                    held_bars = 0
            state = pd.Series(state_arr, index=close.index)
        else:
            state = state_no_timeout

        # ---- Translate state-changes back into entry / exit booleans.
        # The Strategy ABC promises booleans aligned with the input bars, which is what the
        # engines (NautilusEngine e2e) and the strategy_signal_fn adapter into run_experiment consume.
        prev = state.shift(1, fill_value=0.0)
        entries = (state >= 0.5) & (prev < 0.5)
        exits = (state < 0.5) & (prev >= 0.5)

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
