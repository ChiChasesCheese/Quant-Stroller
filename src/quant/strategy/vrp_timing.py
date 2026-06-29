"""Variance-risk-premium equity timing overlay.

Long the underlying while standardized VRP sits above an entry threshold;
flatten when it collapses below an exit threshold. The hysteresis (entry
> exit) keeps the state from chattering on noise around zero.

Design choices
--------------
- **Z-score, not raw VRP**. Implied and realized variance both regime-shift
  by order of magnitude (calm 2017 vs panic 2020). Standardizing by a
  trailing window puts the signal on a stationary scale and is what
  Bekaert-Hoerova use in their predictive regressions.

- **Asymmetric thresholds**. The classic Bollerslev-Tauchen-Zhou result is
  that *high* VRP forecasts positive returns; the *low* side is much
  noisier (some negative VRP days are crisis bottoms = future positive
  returns, others are early-warning = future negative). Entering only on
  the cleanly-signed half and exiting on the other end gives the
  asymmetric trigger.

- **One-bar lag**. The VIX print and the underlying close are both
  end-of-day; we cannot trade them simultaneously. The signal computed
  through bar t is applied starting bar t+1, so the position held during
  bar t+1's return uses only information available at the bar-t close.

- **Long-or-flat, no shorting**. Per the repo Strategy ABC (single-asset,
  binary). Shorting the negative-VRP regime would be a different,
  much-rarer trade and adds short-cost / borrow complications best
  handled at the portfolio layer.

What this is *not*
------------------
- Not a vol-target overlay. It is an indicator-driven on/off, not a
  continuous sizing rule. (Vol-target overlays are tried elsewhere in
  the repo — see ``regime.py`` ``apply_vol_target``.)
- Not a VIX-product trade. It uses VIX as an *information* source to time
  exposure to the equity underlying, not to trade VIX futures or VIX ETFs.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.vrp import VRP
from quant.strategy.base import Signal, Strategy


class VRPTiming(Strategy):
    """Long the underlying when standardized VRP is high; flat when it collapses.

    State machine (using a 1-bar-lagged z-score):

        long  if  vrp_z[t-1] >= entry_z
        flat  if  vrp_z[t-1] <= exit_z
        else  carry previous state

    Args:
        rv_window: trailing window for realized variance (bars).
        z_window: trailing window for the VRP z-score (bars).
            Must be at least 2x ``rv_window`` so the z-score has enough
            independent observations of the underlying realized series.
        entry_z: z threshold above which we are long.
        exit_z: z threshold below which we exit. Must be strictly less
            than ``entry_z`` to avoid same-bar toggle.
    """

    def __init__(
        self,
        rv_window: int = 21,
        z_window: int = 252,
        entry_z: float = 0.0,
        exit_z: float = -1.0,
    ) -> None:
        if rv_window < 2:
            raise ValueError(f"rv_window must be >= 2, got {rv_window}")
        if z_window < 2 * rv_window:
            raise ValueError(f"z_window must be >= 2 * rv_window, got z={z_window} rv={rv_window}")
        if entry_z <= exit_z:
            raise ValueError(
                f"entry_z must be strictly > exit_z, got entry={entry_z} exit={exit_z}"
            )
        self.rv_window = int(rv_window)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.name = f"vrp_timing_rv{rv_window}_z{z_window}_e{entry_z:g}_x{exit_z:g}".replace(
            "-", "m"
        )

    def signals(self, bars: pd.DataFrame) -> Signal:
        if "iv" not in bars.columns:
            raise KeyError(
                "VRPTiming requires bars to have an 'iv' column "
                "(annualized vol decimal, e.g. VIX/100)"
            )
        vrp = VRP(rv_window=self.rv_window)(bars)
        mu = vrp.rolling(self.z_window).mean()
        sd = vrp.rolling(self.z_window).std(ddof=0)
        z = (vrp - mu) / sd.replace(0, np.nan)
        # One-bar lag: a position held during bar t was decided at bar-(t-1) close.
        z_signal = z.shift(1)

        # State machine via ffill of a sparse 0/1 series.
        in_state = pd.Series(np.nan, index=bars.index, dtype=float)
        in_state = in_state.mask(z_signal <= self.exit_z, 0.0)
        in_state = in_state.mask(z_signal >= self.entry_z, 1.0)
        state = in_state.ffill().fillna(0.0)

        prev = state.shift(1, fill_value=0.0)
        entries = (state >= 0.5) & (prev < 0.5)
        exits = (state < 0.5) & (prev >= 0.5)
        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
