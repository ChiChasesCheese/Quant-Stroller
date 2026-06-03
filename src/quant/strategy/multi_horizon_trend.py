"""Multi-horizon trend with Chandelier-ATR exit.

Economic thesis
---------------
A genuine trend is one that shows up at *every* time scale. The classic
Time-Series Momentum (TSMOM) signal of Moskowitz, Ooi & Pedersen
(2012, JFE) is the sign of the 12-month return. Their robustness work
shows the signal survives when shortened to 1m / 3m / 6m horizons — but
each horizon picks up a different mix of noise. AQR's CTA replication
note (Hurst-Ooi-Pedersen 2017, JPM) and Pedersen's "Efficiently
Inefficient" Ch. 12 both report that requiring **agreement across
multiple horizons** materially reduces false positives in chop regimes
without sacrificing capture of large directional moves.

Where this differs from the repo's existing trend strategies
------------------------------------------------------------
- ``sma_crossover.py``  : entry/exit on a single fast/slow SMA cross. No
  multi-horizon confirmation, no ATR-based stop.
- ``trend_following.py``: Donchian channel — entry on N-day high break,
  exit on M-day low break. Single price-extrema rule, no ATR sizing of
  the exit; the strategy is portfolio-level (rotates among an asset
  basket) rather than per-asset trend-detection.
- ``bb_reversion.py``    : counter-trend mean reversion. Mechanically the
  opposite of this strategy.
- ``dual_momentum.py``   : monthly cross-sectional rotation between
  risk assets and a safe asset. Not a single-asset trend detector.

This strategy is per-asset, long-or-flat, and combines two
mechanically-distinct disciplines:

1. **Multi-horizon agreement gate**: enter only when sign(R_1m),
   sign(R_3m), sign(R_6m) all equal +1. Each shorter horizon corrects
   for stale signals in the longer one; the longer horizons protect
   against being faked out by a one-month rip.

2. **Chandelier-ATR exit (LeBeau, 1990s; standard CTA risk tool)**:
   once long, track the highest close since entry. Exit when close
   drops more than ``atr_mult * ATR_atr_window_at_entry`` below that
   running peak. This is a *trailing* stop locked to volatility — wide
   in vol-noisy assets, tight in placid ones. Critically, the ATR is
   sampled *at entry* and held fixed for the duration of the trade;
   re-sampling ATR each bar lets a fading move silently widen its own
   stop. (LeBeau's original rule uses the running ATR, but the
   fixed-at-entry variant is what most practitioner backtests in
   Schwager's "Stock Market Wizards" use.)

3. **Optional regime exit** (off by default): if any of
   sign(R_1m / R_3m / R_6m) flips to negative while we are long, exit
   immediately. Empirically the 1-month return flips frequently in chop
   regimes, so this backstop produces whipsaw that exceeds the protection
   it provides. We expose it as an opt-in ablation knob rather than the
   default; the literature-faithful Elder / LeBeau setup is "multi-horizon
   entry, ATR trailing exit only".

Signal construction (causal)
----------------------------
Indicators, all rolling and shift(1)-ed so today's close is never inside
its own window:

  R_s_t = (close / close.shift(s)).shift(1) - 1     for s in {21, 63, 126}
  ATR_t = Wilder-smoothed TR_14, shifted by 1

Events:

  in_uptrend_t  = (R_21 > 0) AND (R_63 > 0) AND (R_126 > 0)
  entry_event_t = in_uptrend_t AND NOT in_uptrend_{t-1}
  exit_chandelier_t      = close_t < anchor_max_since_entry - atr_mult * atr_at_entry
  exit_regime_t          = NOT in_uptrend_t    (opt-in, off by default)

Position state: walk forward, O(n). At each bar, transition long/flat
based on the events above, tracking ``anchor_max`` and ``anchor_atr``
while in position.

Why path-dependent loop is unavoidable here
-------------------------------------------
``anchor_max`` and ``anchor_atr`` are *per-trade* quantities — they
reset on every entry. There is no vectorized rolling primitive that
"resets on entry" without already knowing the entry timestamps. The
``bb_reversion`` strategy in this repo has the same constraint for its
max-hold counter and resolves it with a single O(n) loop; we follow
the same precedent.

Default parameters (literature, NOT tuned)
------------------------------------------
- ``short_window = 21``   : 1 trading month (Moskowitz et al. 2012 Table I)
- ``mid_window   = 63``   : 3 trading months (idem)
- ``long_window  = 126``  : 6 trading months (idem)
- ``atr_window   = 14``   : Wilder's original 1978 default
- ``atr_mult     = 3.0``  : LeBeau's original Chandelier multiplier

Any parameter sweep over these is for *stability checking*, not for
selecting an in-sample optimum.

What's intentionally NOT here
-----------------------------
- Short side. The TSMOM short-leg literature (Daniel-Moskowitz 2016 on
  momentum crashes) shows the short side has very different cost
  characteristics and crash risk. The repo's single-asset engines are
  also long-only. Disabled by design, not omission.
- Vol-targeted position sizing. The Strategy ABC is long-or-flat; vol
  sizing happens at the portfolio overlay layer (``regime.py``).
- Multiple-position pyramiding. Out of scope for a Strategy ABC, which
  emits one entry/exit event series per asset.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


def _wilder_atr(high: pd.Series, low: pd.Series, close: pd.Series, window: int) -> pd.Series:
    """Wilder's smoothed ATR. Causal: ATR_t uses bars up through t.

    Note: the caller is expected to ``shift(1)`` the result before use
    in a trading decision, exactly as we do for SMAs and Bollinger bands.
    """
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            (high - low).abs(),
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    # Wilder smoothing is an EMA with alpha = 1/N; pandas' ewm gives that
    # with adjust=False, span=N (matches the recursive definition).
    return tr.ewm(alpha=1.0 / window, adjust=False, min_periods=window).mean()


class MultiHorizonTrend(Strategy):
    """Long-or-flat trend strategy gated by 1M/3M/6M agreement, exit on
    Chandelier-ATR or regime flip."""

    def __init__(
        self,
        short_window: int = 21,
        mid_window: int = 63,
        long_window: int = 126,
        atr_window: int = 14,
        atr_mult: float = 3.0,
        regime_exit: bool = False,
    ) -> None:
        """
        Args:
            short_window: bars for short-horizon return (1 trading month).
            mid_window:   bars for mid-horizon return (3 trading months).
            long_window:  bars for long-horizon return (6 trading months).
                Must satisfy ``short_window < mid_window < long_window`` —
                without strict ordering the multi-horizon filter degenerates
                to a single horizon and the strategy collapses to a noisier
                version of ``sma_crossover``.
            atr_window:   Wilder ATR window. 14 is Wilder's original default.
            atr_mult:     Chandelier multiplier. Exit if close falls more than
                ``atr_mult * ATR_at_entry`` below the post-entry running max.
                LeBeau's classic value is 3.0; CTA practitioners use 2.5-4.0.
                Smaller = tighter stop, more whipsaws; larger = give back more.
            regime_exit:  if True, exit immediately whenever ANY of the three
                horizon returns flips negative — even before the chandelier
                triggers. This is the "trend died" backstop. Defaults to
                False because in practice the regime-flip exit is dominated
                by the short-horizon return, which flips frequently in chop
                and causes whipsaw. Keeping it as an off-by-default knob
                for ablation; the literature-faithful Elder / LeBeau setup
                is "multi-horizon entry, ATR trailing exit only".
        """
        if not (1 < short_window < mid_window < long_window):
            raise ValueError(
                f"need 1 < short ({short_window}) < mid ({mid_window}) < long ({long_window})"
            )
        if atr_window < 2:
            raise ValueError(f"atr_window must be >= 2, got {atr_window}")
        if atr_mult <= 0:
            raise ValueError(f"atr_mult must be > 0, got {atr_mult}")
        self.short_window = int(short_window)
        self.mid_window = int(mid_window)
        self.long_window = int(long_window)
        self.atr_window = int(atr_window)
        self.atr_mult = float(atr_mult)
        self.regime_exit = bool(regime_exit)
        self.name = (
            f"mht_{short_window}_{mid_window}_{long_window}"
            f"_atr{atr_window}x{atr_mult:g}"
            f"{'_re' if regime_exit else ''}"
        )

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)
        # bb_reversion built signals from close only; we need OHLC for ATR.
        # When a CSV lacks proper OHLC (e.g. crypto reference rates), the
        # caller should fill high = low = close, which makes the true range
        # collapse to |close - close.shift(1)| — still a defensible vol proxy.
        high = bars["high"].astype(float).reset_index(drop=True)
        low = bars["low"].astype(float).reset_index(drop=True)
        n = len(close)

        # ---- Multi-horizon returns (causal) ----
        # pct_change(N).shift(1) means: the value at bar t reflects
        # (close[t-1] / close[t-1-N]) - 1, which uses NO information from t.
        r_short = close.pct_change(self.short_window).shift(1)
        r_mid = close.pct_change(self.mid_window).shift(1)
        r_long = close.pct_change(self.long_window).shift(1)

        in_uptrend = (
            (r_short > 0).fillna(False) & (r_mid > 0).fillna(False) & (r_long > 0).fillna(False)
        )

        # ---- ATR (causal, shifted) ----
        atr = _wilder_atr(high, low, close, self.atr_window).shift(1)

        # ---- Path-dependent state machine ----
        # The chandelier reference (anchor_max) and the at-entry ATR are
        # per-trade quantities — both reset on every entry. A vectorized
        # rolling cannot express "reset when this boolean fires", so we
        # run a single O(n) pass. Numpy buffers keep it tight.
        close_arr = close.to_numpy(copy=False)
        uptrend_arr = in_uptrend.to_numpy(copy=False)
        atr_arr = atr.to_numpy(copy=False)

        state = np.zeros(n, dtype=np.int8)
        anchor_max = np.nan
        anchor_atr = np.nan
        prev_state = 0
        for t in range(n):
            cur_state = prev_state
            if prev_state == 0:
                # Flat: we may enter if the multi-horizon gate is open and
                # the ATR is defined (Wilder needs ``atr_window`` priors).
                if uptrend_arr[t] and np.isfinite(atr_arr[t]):
                    cur_state = 1
                    anchor_max = close_arr[t]
                    anchor_atr = atr_arr[t]
            else:
                # Long: track running max. Exit on chandelier breach, and
                # optionally on regime flip if ``regime_exit`` is enabled.
                # Note: we update anchor_max AFTER checking the exit so a
                # bar that simultaneously sets a new high and triggers the
                # stop is treated as an exit (conservative — by daily close
                # we cannot tell which happened intraday).
                exit_now = False
                if self.regime_exit and not uptrend_arr[t]:
                    exit_now = True
                if not exit_now and close_arr[t] < anchor_max - self.atr_mult * anchor_atr:
                    exit_now = True
                if exit_now:
                    cur_state = 0
                    anchor_max = np.nan
                    anchor_atr = np.nan
                else:
                    if close_arr[t] > anchor_max:
                        anchor_max = close_arr[t]
            state[t] = cur_state
            prev_state = cur_state

        state_s = pd.Series(state.astype(float), index=close.index)
        prev = state_s.shift(1, fill_value=0.0)
        entries = (state_s >= 0.5) & (prev < 0.5)
        exits = (state_s < 0.5) & (prev >= 0.5)

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
