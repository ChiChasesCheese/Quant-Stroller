"""Overnight-drift state machine: trade long when trailing overnight tug is
positive, flat when it crosses below zero.

Mechanism
---------
See `quant.alpha.overnight` for the return-decomposition theory. The signal
that drives this strategy is the **trailing overnight tug**:

    tug_t = mean_{i in (t-W, t]} (r_overnight_i - r_intraday_i)

Lou-Polk-Skouras (2019, *A Tug of War: Overnight Versus Intraday Expected
Returns*) show that the firm-level tug is persistent and that its sign
predicts the next-period *total* return — the names with a stable overnight
demand premium continue to earn it close-to-close, not just close-to-open.

This strategy expresses that finding as a single-asset long/flat state machine:

  entry_t : tug_{t-1} >= entry_threshold      (signal known by yesterday's close)
  exit_t  : tug_{t-1} <  exit_threshold

with `entry_threshold = 0.0` and `exit_threshold = -eps`. The hysteresis is
deliberate but small: it stops the state from flipping on every zero-crossing
without converting the rule into a vol-managed mimic (`exit_threshold <<
entry_threshold` would do that and is intentionally not exposed).

Causality
---------
We use `tug.shift(1)` in the comparison so the decision at bar t uses only
information knowable at the close of bar t-1. The vectorized backtest engine
adds one more shift at execution (fill at the close of t), so the *total* lag
from signal to fill is two bars — strictly causal, no look-ahead.

Position state
--------------
Donchian-style: entry / exit events are translated into a long/flat state with
a vectorized ffill of a sparse 0/1 series:

      state[t]  = 1 if entry_event[t]
                  0 if exit_event[t]
                  ffill otherwise

Conflict (both events firing the same bar) cannot happen here because the two
thresholds are strictly ordered (exit < entry), but entry wins by construction
just to be safe.

What this does *not* do
-----------------------
- It does not literally trade close→open. A close-to-close fill is what the
  engine produces; the test is whether the tug signal predicts forward total
  returns. This is the falsifiable claim — if it survives validation it earns
  a slot whether or not we can ever capture the leg cleanly intraday.
- It does not vol-scale. Position sizing is the engine's / portfolio
  constructor's job (`apply_vol_target` from `regime.py` is the natural wrap).
- It does not short on negative tug. The Lou-Polk-Skouras evidence on the
  short side is much weaker; doubling gross exposure for an unclear edge is a
  bad trade. Asymmetric long-only is the conservative call.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.overnight import OvernightTug
from quant.strategy.base import Signal, Strategy


class OvernightDrift(Strategy):
    """Long when trailing overnight tug is positive; flat otherwise."""

    def __init__(
        self,
        tug_window: int = 21,
        entry_threshold: float = 0.0,
        exit_threshold: float = -1e-5,
    ) -> None:
        """
        Args:
            tug_window: rolling window (bars) for the overnight-tug factor.
                21 ≈ one month at daily frequency, the Lou-Polk-Skouras
                horizon. Smaller windows (5-10) make the signal noisier and
                trade-heavier; larger windows (42-63) approach a multi-month
                stale-news regime filter.
            entry_threshold: trailing-tug level above which we enter long.
                Default 0.0 — the *sign* of the overnight-vs-intraday wedge
                is the economically meaningful boundary; non-zero entry
                thresholds are intentionally not encouraged.
            exit_threshold: trailing-tug level below which we exit. Must be
                strictly less than `entry_threshold`. Default -1e-5 — pure
                hysteresis to stop micro-flips at exactly zero. Setting this
                significantly more negative would convert the strategy into
                a "tug-momentum" variant whose mechanism is not what the
                paper supports.
        """
        if tug_window < 2:
            raise ValueError(f"tug_window must be >= 2, got {tug_window}")
        if not exit_threshold < entry_threshold:
            raise ValueError(
                f"exit_threshold ({exit_threshold}) must be < entry_threshold "
                f"({entry_threshold}) to define a hysteresis band"
            )
        self.tug_window = int(tug_window)
        self.entry_threshold = float(entry_threshold)
        self.exit_threshold = float(exit_threshold)
        self.name = f"overnight_drift_w{tug_window}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        tug = OvernightTug(window=self.tug_window).compute(bars)
        # Shift by one: decision at bar t uses tug knowable at close of bar t-1.
        tug_lag = tug.shift(1)

        entry_event = (tug_lag >= self.entry_threshold).fillna(False)
        exit_event = (tug_lag < self.exit_threshold).fillna(False)

        # State machine: vectorized ffill of sparse 0/1 events.
        state_events = pd.Series(np.nan, index=bars.index, dtype=float)
        state_events = state_events.mask(exit_event, 0.0)
        state_events = state_events.mask(entry_event, 1.0)  # entry wins on ties
        state = state_events.ffill().fillna(0.0)

        prev = state.shift(1, fill_value=0.0)
        entries = (state >= 0.5) & (prev < 0.5)
        exits = (state < 0.5) & (prev >= 0.5)

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
