"""VRP-gated equity exposure overlay.

Strategy logic
--------------
Given the variance-risk-premium signal (see ``quant.alpha.vrp``), hold the
equity asset *long* when the wedge between implied and realized variance is
above its trailing median (insurance is generously priced — risk-bearing
capital is paid) and *flat* otherwise (insurance is cheap or inverted — the
state historically associated with crises and forward drawdowns).

In contrast to:

  - **Moreira-Muir vol-managed** (rejected as PR #28 / #45): we are *not*
    scaling exposure inversely to a vol estimate. Vol-managed cuts exposure
    whenever realized vol is high, which both implementations showed to
    underperform buy-and-hold in 2008 / 2022 because realized vol is high
    *during the recovery* too. Here, we look at the *spread* between
    implied and realized — implied vol typically *peaks before* realized
    vol troughs, so the VRP wedge collapses *into* a crisis and recovers
    on the back of the rebound. Empirically this gives a meaningfully
    different exposure path.
  - **regime.py** (price MA crossover): regime filter uses lagged price.
    The VRP signal uses lagged *variance estimates from a different
    information set* (options market) — a separate state variable.
  - **BBReversion**: short-horizon counter-trend on price; VRP is a slow
    macro overlay.

Why a *binary* gate, not a continuous exposure
----------------------------------------------
A continuous ``w_t = clip(z, 0, w_max)`` rule introduces a second tunable
(``w_max``) and a turnover penalty that scales with daily-noise in the
z-score. The binary form has exactly one parameter (the threshold), which
makes the parameter-sensitivity report defensible and the cost-robustness
margin honest. Continuous variants are documented in the research note as
ablations.

Inputs
------
A daily bars DataFrame for the *equity asset* (e.g. SPY) with these columns:

  - ts, open, high, low, close, volume    (standard six)
  - vix_close                              (CBOE VIX close on the same date)

The two streams are merged on the trading-day index by the research
harness (see ``research/vrp_timing.py``).

Outputs
-------
``Signal`` with long_entries and long_exits — events, not states — for the
VBT engine to translate into positions.

Causality
---------
- VRP signal is causal in itself (rolling stats; see ``vrp.py``).
- We further ``shift(1)`` the signal at the strategy boundary so the
  position decision at bar t uses information available at bar t-1's close
  only. This means the *worst case* a daily-rebalanced execution can do is
  trade at bar t's close on bar t-1's signal — a realistic SPY ETF
  workflow.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.vrp import VarianceRiskPremium
from quant.strategy.base import Signal, Strategy


class VRPTiming(Strategy):
    """Long the equity when the trailing VRP wedge is above its own median."""

    def __init__(
        self,
        rv_window: int = 21,
        z_window: int = 1260,
        threshold: float = 0.0,
    ) -> None:
        """
        Args:
            rv_window: trailing window (days) for realized variance.
            z_window: trailing window (days) for the z-score normalization
                of the VRP wedge. Five years (1260) is the literature
                default; covers a full vol cycle.
            threshold: z-score above which the regime is "premium-paid =
                long equity". Zero corresponds to the trailing median. Use
                a positive number to demand a *richer* premium before
                taking risk; negative will hold equity even on small
                premium-collapses (closer to buy-and-hold).
        """
        if rv_window < 2:
            raise ValueError(f"rv_window must be >= 2, got {rv_window}")
        if z_window < rv_window:
            raise ValueError(f"z_window ({z_window}) must be >= rv_window ({rv_window})")
        self.rv_window = int(rv_window)
        self.z_window = int(z_window)
        self.threshold = float(threshold)
        self.name = f"vrp_{rv_window}_{z_window}_t{threshold:g}"
        self._factor = VarianceRiskPremium(rv_window=self.rv_window, z_window=self.z_window)

    def signals(self, bars: pd.DataFrame) -> Signal:
        if "vix_close" not in bars.columns:
            raise KeyError(
                "VRPTiming expects a 'vix_close' column on the bars "
                "DataFrame (merge VIX in before calling signals())."
            )
        n = len(bars)
        z = self._factor.compute(bars)

        # Strict causality: today's position uses yesterday's signal.
        z_lag = z.shift(1)
        long_state = (z_lag > self.threshold).fillna(False).astype(int)

        # Turn the long/flat state into entry/exit events.
        prev = long_state.shift(1, fill_value=0)
        entries_arr = ((long_state == 1) & (prev == 0)).to_numpy()
        exits_arr = ((long_state == 0) & (prev == 1)).to_numpy()

        # Reset indices for the engine contract (positional alignment).
        entries = pd.Series(entries_arr, index=range(n), dtype=bool)
        exits = pd.Series(exits_arr, index=range(n), dtype=bool)
        return Signal(long_entries=entries, long_exits=exits)

    def exposure(self, bars: pd.DataFrame) -> pd.Series:
        """Convenience accessor: the actual long/flat exposure path used
        by the strategy. Returned as a 0/1 Series aligned to bars.index.

        Useful for the research harness, where we want to compute basket
        returns and turnover directly without round-tripping through
        ``Signal`` -> engine -> equity curve.
        """
        z = self._factor.compute(bars)
        z_lag = z.shift(1)
        state = (z_lag > self.threshold).fillna(False).astype(float)
        return state.reset_index(drop=True).astype(np.float64)
