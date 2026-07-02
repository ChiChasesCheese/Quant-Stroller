"""Bond term-premium timing: long duration when the curve is steep and the
asset is not in a drawdown.

Economic thesis
---------------
See :mod:`quant.alpha.bond_carry` for the term-premium background. This
strategy is the trading rule that turns the raw carry signal into a
long-only, event-driven bond position. Two composed conditions:

  1. **Carry gate** (``TermSlopeCarry``): the trailing z-score of the
     yield-curve slope must be positive. A positive z means the current
     slope is *above* its 3-year average — the term premium looks
     rich vs the recent regime, and long duration is paid to hold.

  2. **Momentum filter** (asset-specific): the asset's own trailing
     ``mom_window`` return must be non-negative. This gate is what kept
     the strategy out of the 2022 disaster: the curve *inverted* in
     mid-2022 (so the carry gate correctly exits) but TLT had been in
     a hard downtrend since Jan 2022. Even a purely carry-driven rule
     that ignored TLT's own price path would have held on the way down
     as the inversion built up. The momentum filter cuts that tail.

Signal semantics
----------------
Discrete long/flat state, translated back into entry/exit event booleans
that the :class:`quant.strategy.base.Strategy` ABC expects:

  - ``long_entry_t = (carry_z_{t-1} > carry_z_threshold) AND
                     (asset_mom_{t-1} > mom_threshold)``
  - ``long_exit_t  = NOT long_entry_t``  (any gate breaks → flat)

The ``shift(1)`` is applied inside :meth:`signals`; the engine layers a
second shift so nothing at bar ``t`` peeks at ``close_t``. Passing the
truncation-invariance gate under ``run_experiment`` is the empirical
proof the pipeline is causal.

What is intentionally NOT here
------------------------------
- A short leg on inverted curves. Some flavours of this strategy short
  TLT when the slope-z is deeply negative; in practice retail bond
  ETFs are hard to borrow and the short leg's carry is dominated by
  Treasury coupon payments (which the ETF *pays* to shorts). Kept
  long-only.
- Duration-weighted position sizing across a multi-ETF bond basket. That
  belongs in the portfolio construction layer (``vol_target`` /
  ``risk_parity``), not in the single-asset event Strategy.
- A "reverse" carry gate that flips the position when the slope-z
  crosses ``-carry_z_threshold``. This is a discretionary knob, not a
  first-principles feature; the anti-carry regime is rare enough that
  cash outperforms a short (see 2022 ETF carry drag).
"""

from __future__ import annotations

import pandas as pd

from quant.alpha.bond_carry import TermSlopeCarry
from quant.strategy.base import Signal, Strategy


class BondCarryTiming(Strategy):
    """Long the asset when the yield-curve slope-z and asset momentum both agree."""

    def __init__(
        self,
        slope: pd.Series,
        carry_z_window: int = 756,
        carry_z_min_periods: int = 252,
        carry_z_threshold: float = 0.0,
        mom_window: int = 63,
        mom_threshold: float = 0.0,
    ) -> None:
        """
        Args:
            slope: raw yield-curve slope series (e.g. ``UST10Y - UST3M``) —
                tz-aware date index, in the same units on both legs
                (see :func:`quant.alpha.bond_carry.build_term_slope`).
            carry_z_window: rolling window for the slope z-score. Default
                756 daily bars ≈ 3y — long enough to span a full rate cycle
                without hard-coding the current regime.
            carry_z_min_periods: warm-up threshold for the z-score
                (returns NaN before that many observations).
            carry_z_threshold: minimum slope-z to allow a long position.
                Default 0.0 = "slope above its 3y average". Higher
                threshold = fewer, higher-conviction entries.
            mom_window: bars for the trailing return used by the momentum
                filter. Default 63 ≈ 3 months. Long-duration bond
                trends run at multi-month horizons (rates move slowly),
                so shorter windows overfit noise.
            mom_threshold: minimum trailing return to allow entry. Default
                0.0 — "not underwater over the mom_window". Positive
                threshold makes the strategy wait for a real uptrend.
        """
        if carry_z_window < 20:
            raise ValueError(f"carry_z_window must be >= 20, got {carry_z_window}")
        if carry_z_min_periods < 2:
            raise ValueError(f"carry_z_min_periods must be >= 2, got {carry_z_min_periods}")
        if carry_z_min_periods > carry_z_window:
            raise ValueError(
                f"carry_z_min_periods ({carry_z_min_periods}) must be "
                f"<= carry_z_window ({carry_z_window})"
            )
        if mom_window < 2:
            raise ValueError(f"mom_window must be >= 2, got {mom_window}")
        if not isinstance(slope, pd.Series):
            raise TypeError(f"slope must be a pandas Series, got {type(slope).__name__}")
        self.slope = slope.astype(float).sort_index()
        self.carry_z_window = int(carry_z_window)
        self.carry_z_min_periods = int(carry_z_min_periods)
        self.carry_z_threshold = float(carry_z_threshold)
        self.mom_window = int(mom_window)
        self.mom_threshold = float(mom_threshold)
        self.name = (
            f"bond_carry_z{carry_z_window}"
            f"_zthr{carry_z_threshold:g}"
            f"_m{mom_window}"
            f"_mthr{mom_threshold:g}"
        )

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)

        carry = TermSlopeCarry(
            self.slope,
            z_window=self.carry_z_window,
            z_min_periods=self.carry_z_min_periods,
        )
        # TermSlopeCarry aligns the exogenous slope onto the bars calendar.
        z = carry.compute(bars).reset_index(drop=True)
        z_prev = z.shift(1)

        mom = close.pct_change(self.mom_window)
        mom_prev = mom.shift(1)

        carry_ok = (z_prev > self.carry_z_threshold).fillna(False)
        mom_ok = (mom_prev > self.mom_threshold).fillna(False)
        want_long = carry_ok & mom_ok

        # Event booleans: entry where we newly turn long, exit where we newly
        # go flat. Fill an implicit flat-before-start prior.
        state = want_long.astype(bool)
        prev_state = state.shift(1, fill_value=False)
        entries = state & ~prev_state
        exits = ~state & prev_state

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
