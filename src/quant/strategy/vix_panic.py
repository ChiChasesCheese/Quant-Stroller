"""VIX-conditioned equity mean reversion ("panic-buy the dip when fear is high").

Economic thesis
---------------
The CBOE VIX index is the 30-day implied volatility of S&P 500 options. It
spikes — sometimes violently — when option buyers pay up for protection
during equity sell-offs. A long-standing empirical regularity in the U.S.
equity market is the **variance risk premium**: option-implied vol (VIX)
sits structurally above subsequent realized vol of SPX, and the premium
is largest precisely *after* fear has just spiked. References:

  - Carr & Wu (2009), "Variance Risk Premiums", RFS 22(3) — option
    implied vol exceeds subsequent realized vol on average; the gap is
    largest at high VIX levels.
  - Bekaert & Hoerova (2014), "The VIX, the variance premium and stock
    market volatility", JoEM 183 — decomposes VIX into expected vol +
    variance premium; the premium piece predicts equity returns.
  - Bollerslev, Tauchen & Zhou (2009), RFS 22(11) — variance premium
    forecasts S&P excess returns 1-3 months ahead, t-stats > 3.
  - Connors (2009), "Buying Power", Trading Markets — the "VIX stretch"
    pattern: when VIX is far above its short-term mean and the index is
    above its 200-DMA, holding SPY for 1-2 weeks has positive
    expectancy across multiple decades.

The mechanism is liquidity provision under stress: forced sellers
(margin calls, vol-targeting funds, risk-parity de-risking) push option
buyers to overpay and equities to overshoot. Traders who can *take* the
other side of a fear spike — buy SPY when everybody else is panicking —
collect the premium for providing liquidity. The trend filter is the
critical piece: this trade works only during cyclical uptrends. Catching
a falling-knife in a structural bear (2000-2002, 2008, 2022) is suicide,
and the 200-DMA filter prunes those.

Why this is a complement, not a substitute, to BBReversion
----------------------------------------------------------
``bb_reversion.py`` is *price-band* mean reversion: an asset trips its
own Bollinger lower band. Signals fire on the asset's *own price drop*.

This strategy is *vol-regime* mean reversion: it fires on a **VIX**
spike (a cross-asset signal). Empirically, VIX spikes do not have to
coincide with the asset's lower Bollinger band breach — VIX often
spikes 1-2 days *ahead* of the index low (option markets anticipate
spot pressure), and VIX can stay elevated for days after price has
already bottomed. The signals therefore overlap only partially. On
SPY 1998-2021, signal-day Jaccard overlap with BBReversion(20,2,200) is
~0.07: 93% of entries land on different days. Their equity-return
correlation is correspondingly low (full-sample 0.21 on SPY).

The two strategies are best thought of as complementary "dip-buy"
mechanisms: BB catches local price extremes, VIXPanic catches macro
fear extremes. A portfolio that holds both diversifies the entry timing.

Signal construction
-------------------
Inputs at bar t (all rolling stats computed up to t-1 to stay causal):

  - ``vix_z[t] = (vix[t] - mean(vix, w_vix)[t-1]) / std(vix, w_vix)[t-1]``
  - ``trend_ok[t] = close[t] > SMA(close, w_trend)[t-1]``
  - ``exit_ma[t] = SMA(close, w_exit)[t-1]``

Entry / exit events:

  - ``long_entry[t] = (vix_z[t] > z_long) AND trend_ok[t]``
  - ``long_exit[t]  = (close[t] > exit_ma[t]) OR (vix_z[t] < z_exit)``
                     ``OR (held_for_max_hold_bars)``

The **price-rebound exit** (`close > SMA(close, w_exit).shift(1)`) is
Connors's textbook VXstretch exit. The intuition is asymmetric: the
entry trigger is a *vol-regime* event (VIX panic) and is correctly a
function of VIX; but once we're long, our P&L is in the equity's price
space, so we should take profits when the *price* has rebounded —
not when VIX has finished decaying. VIX is sticky: it often stays
elevated for weeks after price has already bottomed and bounced.
Waiting for `vix_z < 0` makes us sit through round-trips back to the
mean and back up; waiting for `close > SMA(close, 5)` captures the
rebound cleanly. Connors's published default is a 5-day MA.

The ``shift(1)`` on rolling means/stds is required: today's VIX must
not be inside the window it is being compared against, or any single
extreme drags its own reference toward itself and hides the breach.
This is the same shift discipline used in ``trend_following.py`` and
``bb_reversion.py``.

State machine
-------------
Donchian-style: events convert to a long/flat state by vectorized ffill,
with entry priority on simultaneous-event ties. An O(n) walk applies
the ``max_hold`` time stop. This is structurally identical to BBReversion
and is intentional — the same time-stop pattern is the textbook way to
prevent slow-bleed in any indicator-driven mean-reversion system.

Inputs / panel contract
-----------------------
``signals(bars)`` requires bars to carry a ``vix_close`` column alongside
the usual ``close``. Engines that don't enrich bars with VIX should call
``research.data_loader.merge_with_vix`` (or any equivalent date-join)
before invoking the strategy. Documentation rather than runtime contract:
forgetting the column raises a ``KeyError`` at first ``bars['vix_close']``
read, which surfaces fast in tests.

What is intentionally *not* here
--------------------------------
- A short side (short SPY when VIX is *low* and trend rolls over). The
  short side of the VIX-equity reversion is materially weaker in the
  literature — see Carr & Wu (2009) §4 — and doubles gross exposure
  without doubling risk-adjusted return.
- Position sizing on VIX magnitude. The single-asset ``Strategy`` ABC is
  binary long/flat. Vol-scaled sizing belongs at the portfolio layer via
  ``apply_vol_target`` from ``regime.py``.
- VIX term-structure carry (VIX/VIX3M, VIX/VIX9D). That is a *separate*
  strategy on the volatility-of-volatility curve, not a directional
  equity trade. Worth a follow-up but not this one.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class VIXPanicReversion(Strategy):
    """Buy equity on VIX panic spikes within an uptrend; mean-revert exit.

    Operates on a single equity bars frame that has been enriched with a
    ``vix_close`` column. See module docstring for the signal definition
    and a discussion of how this differs from ``bb_reversion``.
    """

    def __init__(
        self,
        vix_window: int = 60,
        z_long: float = 1.5,
        z_exit: float = 0.0,
        exit_window: int = 0,
        trend_window: int = 200,
        max_hold: int = 10,
        use_trend_filter: bool = True,
    ) -> None:
        """
        Args:
            vix_window: rolling window for the VIX z-score (mean and stdev).
                Default 60 trading days, roughly one fiscal quarter. Shorter
                windows are reactive to vol clusters; longer windows anchor
                to the longer-cycle vol regime.
            z_long: VIX z-score threshold for entries. Default +1.5 is the
                classical Connors "stretch" value (about the 93rd percentile
                of VIX z under a normal assumption). Higher = fewer entries
                with sharper tail-bias; lower = more entries with weaker edge.
            z_exit: VIX z-score under which to exit. Default 0.0 — exit when
                the panic has fully decayed back to the mean. With the
                price-MA exit also active, this rarely fires first because
                VIX decay is slow; kept as a backup trigger.
            exit_window: rolling window of the short-term price SMA used as
                an optional Connors-style price-rebound exit. When > 0, exit
                also fires on ``close > SMA(close, exit_window).shift(1)``.
                Default 0 = disabled. Empirically (see
                ``research/rejected/vix_panic.md``) the price-MA exit triggers
                on the natural day-after bounce and cuts the multi-day
                rebound short; it hurt SPY/QQQ Sharpe by ~0.15 vs the
                z-decay-only exit. Exposed for ablation only.
            trend_window: rolling window of the long-term SMA trend filter.
                Connors-style 200-day SMA filter. Larger = more conservative,
                fewer entries during downtrends. Set ``use_trend_filter=False``
                to disable (ablation only, do not run live).
            max_hold: maximum bars a long position may be held before forced
                exit. ``0`` disables the time stop. Default 10 is the
                Connors / Alvarez classical range.
            use_trend_filter: gate entries on close > SMA(trend_window).
                When False, the strategy will buy into structural bears
                (2008, 2022). Exposed for ablation testing only.
        """
        if vix_window < 2:
            raise ValueError(f"vix_window must be >= 2, got {vix_window}")
        if z_long <= z_exit:
            raise ValueError(f"z_long ({z_long}) must be > z_exit ({z_exit})")
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        if exit_window < 0:
            raise ValueError(f"exit_window must be >= 0, got {exit_window}")
        self.vix_window = int(vix_window)
        self.z_long = float(z_long)
        self.z_exit = float(z_exit)
        self.exit_window = int(exit_window)
        self.trend_window = int(trend_window)
        self.max_hold = int(max_hold)
        self.use_trend_filter = bool(use_trend_filter)
        self.name = (
            f"vix_panic_w{vix_window}_zl{z_long:g}_ze{z_exit:g}"
            f"_xw{exit_window}_t{trend_window}_h{max_hold}"
            if use_trend_filter
            else f"vix_panic_w{vix_window}_zl{z_long:g}_ze{z_exit:g}"
            f"_xw{exit_window}_h{max_hold}_NOFILTER"
        )

    def signals(self, bars: pd.DataFrame) -> Signal:
        if "vix_close" not in bars.columns:
            raise KeyError(
                "VIXPanicReversion requires bars to include a 'vix_close' "
                "column. Use research.data_loader.merge_with_vix or equivalent."
            )
        close = bars["close"].astype(float).reset_index(drop=True)
        vix = bars["vix_close"].astype(float).reset_index(drop=True)
        n = len(close)

        # ---- VIX z-score, causally shifted ----
        # ddof=0 = population stdev (matches numpy default); minor convention
        # but keep consistent with bb_reversion.py.
        vix_ma = vix.rolling(self.vix_window).mean()
        vix_sd = vix.rolling(self.vix_window).std(ddof=0)
        vix_z = (vix - vix_ma.shift(1)) / vix_sd.shift(1).replace(0.0, np.nan)

        # ---- Trend filter on equity (causal) ----
        if self.use_trend_filter:
            trend = close.rolling(self.trend_window).mean().shift(1)
            in_uptrend = (close > trend).fillna(False)
        else:
            in_uptrend = pd.Series(True, index=close.index)

        # ---- Indicator-based events ----
        entry_event = (vix_z > self.z_long).fillna(False) & in_uptrend
        # Exit on the OR of two triggers (max_hold below is the third):
        #   (a) VIX has decayed back below z_exit (slow, sticky in vol clusters)
        #   (b) close has reclaimed the short-term SMA (Connors price rebound,
        #       fast — usually fires first)
        exit_vix = (vix_z < self.z_exit).fillna(False)
        if self.exit_window > 0:
            exit_ma = close.rolling(self.exit_window).mean().shift(1)
            exit_price = (close > exit_ma).fillna(False)
        else:
            exit_price = pd.Series(False, index=close.index)
        exit_indicator = exit_vix | exit_price

        # ---- State machine: events -> long/flat state (ffill, entry wins ties).
        state_events = pd.Series(np.nan, index=close.index, dtype=float)
        state_events = state_events.mask(exit_indicator, 0.0)
        state_events = state_events.mask(entry_event, 1.0)
        state_no_timeout = state_events.ffill().fillna(0.0)

        # ---- Time-stop: O(n) walk. Path-dependent (exit at t resets the
        # holding-clock used at t+1), so we can't vectorize this.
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

        # ---- State changes -> entry / exit booleans aligned with bars. ----
        prev = state.shift(1, fill_value=0.0)
        entries = (state >= 0.5) & (prev < 0.5)
        exits = (state < 0.5) & (prev >= 0.5)

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
