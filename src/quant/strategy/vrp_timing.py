"""VRP-conditioned long-flat timing strategy.

Trades the underlying when the Variance Risk Premium is *wide* (the
options market is pricing rich insurance) and stays flat when VRP is
narrow or inverted. See ``quant.alpha.vrp`` for the economic story and
the academic references.

Distinct from existing repository strategies
--------------------------------------------
- Not momentum / trend: the signal does not look at price returns at all.
- Not pairs / cointegration: single asset, no spread.
- Not calendar / seasonal: condition is path-dependent on vol surface.
- Not across-time vol-targeting (Moreira-Muir): we condition on the
  *wedge* between implied and realised variance, not on realised vol
  alone — the previously-rejected vol-managed sleeves all scale by
  ``1 / RV`` and crucially *under-perform in 2008 / 2022* because they
  de-lever after the spike. VRP is forward-looking through the IV leg
  and therefore behaves differently across crises.

Data contract
-------------
``signals(bars)`` expects a bars DataFrame with both ``close`` (the asset
being traded) and ``vix_close`` (same-day VIX close, %) columns. Callers
join the VIX onto whatever asset they are timing — S&P 500, an FX risk-on
proxy (AUD/USD), or any other risky asset whose carry/return premium
co-moves with the equity VRP.

Signal rule
-----------
Let VRP_t be the smoothed Variance Risk Premium at end-of-bar t (see
``VRPFactor``). The state machine is

    z_t   = trailing z-score of VRP_t (window = ``zscore_window``)
    state = 1   if  z_t >  long_threshold
            0   if  z_t <  flat_threshold
            ffill   otherwise (carry the previous state — Schmitt trigger)

The Schmitt-trigger hysteresis prevents the strategy from churning when
VRP wobbles around zero in normal regimes. ``flat_threshold`` < 0 is the
intended use; the brief asymmetry ensures the strategy spends most of
its time long (vol premium is positive on average) and only de-risks
when the premium genuinely collapses.

The strategy is causal: the threshold check uses ``VRP_t`` shifted by
one bar at signal-emission time, so the execution at *t+1* (which the
engine applies on top of the strategy output) uses information known
strictly before *t+1*.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.vrp import VRPFactor, vrp_zscore
from quant.strategy.base import Signal, Strategy


class VRPTiming(Strategy):
    """Long when VRP z-score breaches ``long_threshold``; flat when it
    breaches ``flat_threshold``; ffill in between.

    Args:
        rv_window: window for trailing realised variance (bars).
        smoothing: rolling-mean window for the raw VRP series (bars).
        zscore_window: trailing window for the VRP z-score (bars).
        long_threshold: z-score above which we long the underlying.
        flat_threshold: z-score below which we go flat. Must be strictly
            less than ``long_threshold`` (the hysteresis band).

    The defaults (rv=21, smoothing=5, z-window=252, long=0.0, flat=-0.75)
    were chosen from the literature, not tuned on the test set: 21 bars
    is the standard monthly RV window (BTZ 2009), 252-bar z-score gives
    a one-year reference scale, and the asymmetric ``-0.75`` flat
    threshold is the canonical "1-sigma-ish" risk-off trigger.
    """

    def __init__(
        self,
        rv_window: int = 21,
        smoothing: int = 5,
        zscore_window: int = 252,
        long_threshold: float = 0.0,
        flat_threshold: float = -0.75,
    ) -> None:
        if flat_threshold >= long_threshold:
            raise ValueError(
                f"flat_threshold ({flat_threshold}) must be < long_threshold "
                f"({long_threshold}) — the hysteresis band must be open"
            )
        self.rv_window = int(rv_window)
        self.smoothing = int(smoothing)
        self.zscore_window = int(zscore_window)
        self.long_threshold = float(long_threshold)
        self.flat_threshold = float(flat_threshold)
        self.name = (
            f"vrp_t{rv_window}_{smoothing}_z{zscore_window}_L{long_threshold:g}_F{flat_threshold:g}"
        )

    def signals(self, bars: pd.DataFrame) -> Signal:
        if "vix_close" not in bars.columns:
            raise KeyError("VRPTiming requires a 'vix_close' column on the bars frame")
        vrp = VRPFactor(rv_window=self.rv_window, smoothing=self.smoothing).compute(bars)
        z = vrp_zscore(vrp, window=self.zscore_window)
        z_lagged = z.shift(1)

        long_trigger = (z_lagged > self.long_threshold).fillna(False)
        flat_trigger = (z_lagged < self.flat_threshold).fillna(False)

        state_events = pd.Series(np.nan, index=bars.index, dtype=float)
        state_events = state_events.mask(flat_trigger, 0.0)
        state_events = state_events.mask(long_trigger, 1.0)
        state = state_events.ffill().fillna(0.0)

        prev = state.shift(1, fill_value=0.0)
        entries = (state >= 0.5) & (prev < 0.5)
        exits = (state < 0.5) & (prev >= 0.5)
        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
