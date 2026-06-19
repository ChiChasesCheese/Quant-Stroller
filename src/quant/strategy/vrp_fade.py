"""Volatility-Risk-Premium fade: long the underlying after an implied-vol spike.

Research status (2026-06-19)
----------------------------
**Not graduated to the production strategy lineup.** Literature-default
parameters (vix_window=20, entry_z=1.5, trend_window=200, max_hold=10)
clear net-of-cost Sharpe ~0.2-0.3 on SPY / AAPL / META over 2019-2026 but
fall short of the round's Sharpe-1.0 acceptance bar, and the OOS 70/30
split is unfavorable on META due to the 2025-2026 cycle-high regime
falling entirely in the test window. See ``research/rejected/vrp_fade.md``
for the full report, including the regime decomposition, parameter grid,
and conditions under which a refined variant would be worth retrying.

The class + tests are kept in the tree as well-tested, reusable
infrastructure: the VIX-alignment + z-score plumbing is the right shape
for any future variance-premium / vol-conditioned strategy, and the test
suite encodes its causality + state-machine contracts.

Economic thesis
---------------
The *variance risk premium* (VRP) — the persistent gap between option-implied
variance and subsequently realized variance — is one of the most-documented
risk premia in modern asset pricing:

  - Bollerslev, Tauchen & Zhou (2009), "Expected Stock Returns and Variance
    Risk Premia" (RFS): VRP predicts equity returns at 1-12 month horizons.
  - Carr & Wu (2009), "Variance Risk Premiums" (RFS): the gap is large
    (~3-5% ann.) and statistically robust across indices and single names.
  - Bekaert & Hoerova (2014), "The VIX, the variance premium and stock
    market volatility" (JEcon): decomposes VIX² into a realized-vol
    expectation and a risk-premium component; the latter is what predicts
    returns.
  - Drechsler & Yaron (2011) generalize this in a long-run-risk framework.

Mechanism: when VIX (a near-term implied-vol gauge) spikes, option-buyers
are paying *more* per unit of realized risk than usual — risk aversion is
elevated. Empirically, the realized return on the underlying that follows
such spikes is positive and risk-adjusted attractive, because the spike
itself overprices the forward distribution.

The cleanest way to harvest VRP is to *sell* options (short straddles,
delta-hedged variance swaps). But that requires options data + a derivatives
broker. The next-best, available to a long-only spot equity strategy, is
to **fade the panic in the underlying**: enter long after the VIX spike,
exit when the spike normalizes.

We add two guardrails:

1. **Trend filter** — only fade panic in an *uptrend* (close > N-day SMA).
   In a confirmed bear market the spike often isn't fear-overpricing; it's
   genuine repricing of much worse fundamentals. Same idea as BBReversion's
   200-DMA gate; same Connors-Alvarez literature support.
2. **Max-hold time stop** — VRP-fade trades that go wrong tend to go very
   wrong (catching falling knives in a regime flip). A hard time cap
   bounds the tail. Connors-style default is 5-10 daily bars.

Why this is genuinely orthogonal to the rest of the repo
--------------------------------------------------------
The repo at HEAD ships twelve strategies, almost all of which respond to
*price action on the underlying*:

  - Trend / momentum (cs_momentum, dual_momentum, dual_momentum_v2,
    momentum_tilted_rp, topk_momentum_rp, trend_following) — price-rank or
    breakout signals.
  - Mean reversion (bb_reversion, grid, sma_crossover) — bands on the
    underlying's own price.
  - Risk allocation (risk_parity, universal_rp, regime) — vol overlays on
    a price-driven allocation.

None of them read from an *external implied-vol signal* (VIX). VRP-fade
does, so its entry timing is mechanically uncorrelated with strategies
keyed off the same underlying's price band. The bar-by-bar realized
correlation on SPY equity curves should be well below 0.4, satisfying the
diversification criterion of the round.

Signal construction
-------------------
Given the underlying's bars + a VIX close series:

  vix_t   = aligned VIX close at the same UTC date as bar t
  vix_ma  = SMA_{vix_window}(vix) shifted by 1                   # causal
  vix_sd  = std_{vix_window}(vix) shifted by 1                   # causal
  z_t     = (vix_{t-1} - vix_ma_{t-1}) / vix_sd_{t-1}            # causal
  trend_t = SMA_{trend_window}(close) shifted by 1               # causal

Entry / exit *events* (boolean series aligned with bars):

  long_entry_t = (z_t > entry_z) AND (close_t > trend_{t-1})
  long_exit_t  = (z_t < exit_z) OR (held_for >= max_hold)

The strict shift(1) on every rolling stat ensures bar-t signals depend
only on data through bar t-1. This is the same discipline applied in
``trend_following.py`` and ``bb_reversion.py``.

VIX alignment
-------------
VIX trades on the CBOE during US-equity hours; for daily bars it shares
the equity calendar exactly. Crypto bars (BTC/USDT daily UTC) include
weekends and US holidays when VIX does not. We forward-fill the VIX
series onto the bars' index — i.e. on a Sunday BTC bar we use Friday's
VIX. ffill is strictly causal (never reads future bars). On a non-trading
US holiday the same logic applies.

What is intentionally *not* here
--------------------------------
- A volatility-of-volatility second-moment term (``VVIX``). The single-
  series VIX z-score is the parsimonious version; adding VVIX adds a
  parameter and a data dependency for marginal improvement.
- Short-side fade of *low* VIX (sell into complacency). The downside
  asymmetry is well-documented: low VIX persists for years before
  reverting, so the carry is poor and the tail is one-sided.
- Position-sizing scaled by the z-score magnitude. Strategy ABC is
  binary (long/flat). For continuous sizing, wrap with the vol-target
  overlay in ``regime.py``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class VRPFade(Strategy):
    """Long the underlying after a VIX spike (within an uptrend); time-stop exit."""

    def __init__(
        self,
        vix: pd.Series,
        vix_window: int = 20,
        entry_z: float = 1.5,
        exit_z: float = 0.0,
        trend_window: int = 200,
        max_hold: int = 10,
        use_trend_filter: bool = True,
    ) -> None:
        """
        Args:
            vix: VIX close series, tz-aware UTC index, daily bars. Need not
                exactly match the underlying's timestamps; we re-index +
                ffill onto the bars' ts column (causal).
            vix_window: rolling window for VIX SMA + stdev (z-score denominator).
                Default 20 = roughly one trading month, matches Bollerslev's
                horizon for the variance-premium predictor.
            entry_z: z-score threshold for "panic" entry. 1.5 = top ~7%
                of the standard-normal CDF, i.e. one fat-tail spike.
                Smaller = more entries, lower per-trade edge.
            exit_z: z-score level at which the panic is judged "over"
                and the position is exited. Default 0.0 = mean revert.
                Setting exit_z < entry_z is mandatory (state-machine sanity).
            trend_window: rolling window of the long-term SMA trend filter.
                200 = canonical "200-DMA". Set ``use_trend_filter=False``
                to disable (don't tune this knob; it's a design switch).
            max_hold: max bars to hold a position before forced flat. 0
                disables. 10 ~ two trading weeks, matches Connors classics.
            use_trend_filter: gate entries on close > SMA(trend_window).
                When False the strategy is the *naive* VRP fade — exposed
                here for ablation only, never as a live config.

        Raises:
            ValueError: on invalid args (non-positive windows, non-monotonic
                entry/exit thresholds, etc.)
        """
        if vix_window < 2:
            raise ValueError(f"vix_window must be >= 2, got {vix_window}")
        if entry_z <= exit_z:
            raise ValueError(
                f"entry_z ({entry_z}) must be > exit_z ({exit_z}) "
                "for a valid mean-revert state machine"
            )
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        if not isinstance(vix, pd.Series):
            raise TypeError(f"vix must be a pd.Series, got {type(vix).__name__}")
        if vix.empty:
            raise ValueError("vix series is empty")
        if not isinstance(vix.index, pd.DatetimeIndex):
            raise TypeError("vix index must be a DatetimeIndex")
        if vix.index.tz is None:
            raise ValueError("vix index must be tz-aware (UTC)")

        self.vix = vix.sort_index().astype(float)
        self.vix_window = int(vix_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.trend_window = int(trend_window)
        self.max_hold = int(max_hold)
        self.use_trend_filter = bool(use_trend_filter)
        self.name = (
            f"vrp_fade_w{vix_window}_z{entry_z:g}_t{trend_window}_h{max_hold}"
            if use_trend_filter
            else f"vrp_fade_w{vix_window}_z{entry_z:g}_h{max_hold}_NOFILTER"
        )

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)
        ts = pd.to_datetime(bars["ts"], utc=True)
        n = len(close)

        # ---- Align VIX onto bars' index (causal: ffill never reads ahead).
        # We reindex by timestamp (UTC), then ffill, then drop the original
        # index so we can manipulate alongside close by integer position.
        vix_aligned = (
            self.vix.reindex(self.vix.index.union(ts))
            .sort_index()
            .ffill()
            .reindex(ts)
            .reset_index(drop=True)
        )

        # ---- VIX z-score, strictly shifted by 1 for causality.
        vix_ma = vix_aligned.rolling(self.vix_window).mean()
        vix_sd = vix_aligned.rolling(self.vix_window).std(ddof=0)
        # Replace exact-zero stdev with NaN so we don't divide by zero
        # during constant-VIX runs (data-quality artefact).
        z = ((vix_aligned - vix_ma) / vix_sd.replace(0.0, np.nan)).shift(1)

        # ---- Trend filter on the underlying.
        if self.use_trend_filter:
            trend = close.rolling(self.trend_window).mean().shift(1)
            in_uptrend = (close > trend).fillna(False)
        else:
            in_uptrend = pd.Series(True, index=close.index)

        # ---- Indicator-based events.
        entry_event = (z > self.entry_z).fillna(False) & in_uptrend
        exit_indicator = (z < self.exit_z).fillna(False)

        # ---- State machine: convert events to a long/flat state.
        # Entry has priority if both fire (mathematically impossible by
        # construction since entry_z > exit_z, but keep the order safe).
        state_events = pd.Series(np.nan, index=close.index, dtype=float)
        state_events = state_events.mask(exit_indicator, 0.0)
        state_events = state_events.mask(entry_event, 1.0)
        state_no_timeout = state_events.ffill().fillna(0.0)

        # ---- Time stop. One forward pass; can't vectorize because the
        # holding clock is path-dependent (a forced exit at t resets the
        # counter used at t+1). Same pattern as bb_reversion.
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
        prev = state.shift(1, fill_value=0.0)
        entries = (state >= 0.5) & (prev < 0.5)
        exits = (state < 0.5) & (prev >= 0.5)

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
