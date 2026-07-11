"""Term-structure-gated short-vol carry (contango harvesting).

Economic thesis
---------------
The VIX futures curve trades in *contango* (VIX3M > VIX) on ~80% of days
because index-option buyers pay a persistent variance risk premium. A
constant-maturity long-VIX-futures ETP (VXX) then rolls *down* the curve
daily and bleeds; the mirror-image short position (SVXY / synthetic
short-VIX-future) *harvests* the roll yield. See Simon & Campasano
("Long Volatility Strategies with VIX Futures", 2014) and Whaley
("Trading Volatility", 2013).

Signal
------
For each bar ``t`` we compute the slope

        slope(t) = VIX3M(t) / VIX(t)

and enter a short-vol position over ``t+1`` when

  1. slope(t)  >  ``slope_threshold``        (contango is *strict* enough), AND
  2. VIX(t)    <  ``vix_max``                (short-vol is *not* opened when
                                              spot vol is already elevated ---
                                              the Whaley "vol-shock" filter
                                              that survives most known
                                              blow-ups incl. Feb-2018).

Both filters use only data at ``t`` and are shifted by one bar (the harness
lags weights again) so no future data can leak. When either filter is
false the position is flat (0), never inverted.

Position return convention
--------------------------
This strategy emits *entry / exit booleans* on a synthetic instrument
whose close series is chosen by the research script --- either

  (a) a synthetic constant-30-day short-VIX-futures index built by the
      research script (``short_vol_index`` in ``bundle["close"]``), or
  (b) the actual SVXY / -1x VIX ETP (when locally available).

The ``VectorEngine`` marks any long entry close-to-close on that instrument,
so the strategy is engine-agnostic: it just says *hold the short-vol
vehicle over `t+1` when the two filters fire at `t`*.

Why this is different from ``vrp_term_structure`` (already PASS)
----------------------------------------------------------------
The existing ``vrp_term_structure`` overlay (``research/vrp_term_structure_e2e.py``)
*long*s SPX under (VRP>0 ∧ contango) --- a **risk-off overlay** on the
equity book (edge = drawdown reduction, not extra return; ledger PASS but
positioned as sizing tool). This strategy *shorts* an explicit VIX vehicle
under contango --- a **premium-harvest sleeve** whose return path is
mechanically de-correlated from long-equity carry (short-vol is short
gamma). Same *data* (VIX / VIX3M), opposite *return leg*.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class VolCarryTS(Strategy):
    """Contango-gated short-vol carry with a spot-vol filter.

    Args
    ----
    slope_threshold:
        Contango is considered strict enough when ``VIX3M/VIX > slope_threshold``.
        Simon-Campasano use ``slope_threshold = 1.0`` (any strict contango);
        the default here is ``1.0``. Robustness is tested across
        ``{1.00, 1.02, 1.05}`` in the research script.
    vix_max:
        Do *not* open the short-vol position when spot ``VIX >= vix_max``.
        This is the classic "vol-shock" filter --- see Whaley (2013). At
        ``+inf`` the filter is a no-op; the default is ``20.0`` (below the
        long-run VIX median, ~19). Robustness across ``{15, 20, 25, inf}``
        is in the research script.

    Bars contract
    -------------
    ``signals`` expects the bar frame to carry columns ``vix`` and ``vix3m``
    (the two level series). The frame *may* also carry a ``close`` column
    (the synthetic short-vol instrument's price) --- it is used by the
    harness to book P&L; the strategy itself doesn't touch it.
    """

    def __init__(
        self,
        slope_threshold: float = 1.0,
        vix_max: float = 20.0,
    ) -> None:
        if not np.isfinite(slope_threshold) or slope_threshold <= 0.0:
            raise ValueError(
                f"slope_threshold must be a finite positive number, got {slope_threshold!r}"
            )
        if not (np.isfinite(vix_max) or vix_max == float("inf")) or vix_max <= 0.0:
            raise ValueError(f"vix_max must be a positive number (or +inf), got {vix_max!r}")
        self.slope_threshold = float(slope_threshold)
        self.vix_max = float(vix_max)
        self.name = f"vol_carry_ts_s{slope_threshold:g}_vmax{vix_max:g}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        if "vix" not in bars.columns or "vix3m" not in bars.columns:
            raise KeyError("VolCarryTS requires 'vix' and 'vix3m' columns on the bar frame")

        vix = bars["vix"].astype(float).reset_index(drop=True)
        vix3m = bars["vix3m"].astype(float).reset_index(drop=True)

        vix_safe = vix.where(vix > 0.0)
        slope = (vix3m / vix_safe).replace([np.inf, -np.inf], np.nan)

        # Shift the two filters by one bar: the entry decision at t reads slope
        # and vix at t-1 (only. The engine will still lag weights, so this is
        # the belt-and-braces truncation-safe form.)
        contango = (slope > self.slope_threshold).shift(1)
        vol_ok = (vix < self.vix_max).shift(1)

        state = (contango & vol_ok).fillna(False).astype(bool)

        prev = state.shift(1, fill_value=False)
        entries = state & (~prev)
        exits = (~state) & prev

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )


__all__ = ["VolCarryTS"]
