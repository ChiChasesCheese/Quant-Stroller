"""Linear-regression-slope trend rule: hold while the fitted line points up.

The single-instrument form of :mod:`quant.alpha.linreg_slope` behind the
:class:`~quant.strategy.base.Strategy` seam, so the same rule the research battery runs
as a panel signal can also be handed to ``NautilusEngine`` for execution realism.

State is the sign of the slope, not the crossing itself: ``long_entries`` fires on the bar
the state *becomes* long and ``long_exits`` on the bar it stops being long, so the position
is "in while slope > 0" rather than "in for K bars after a cross". ``r2_min`` is the
classic fit-quality filter — a window whose R² is below it (or NaN, i.e. not yet a full
window) counts as no state at all, which flattens the book rather than flipping it.
"""

from __future__ import annotations

from typing import Literal

import pandas as pd

from quant.alpha.linreg_slope import (
    Normalize,
    linreg_r2,
    linreg_slope,
    slope_breakout_state,
)
from quant.strategy.base import Signal, Strategy

#: ``"none"`` = the sign rule (in while the slope is positive). ``"breakout"`` = the source
#: note's rule: a slope flip only arms a level and price has to break it — see
#: :func:`quant.alpha.linreg_slope.slope_breakout_state`.
Confirm = Literal["none", "breakout"]


class LinregSlopeStrategy(Strategy):
    """Long while the rolling OLS slope is positive; optionally short while negative.

    ``confirm="breakout"`` switches to the price-confirmed variant, where a slope flip is only
    an *arming* event and the position opens on the break of the level it armed."""

    def __init__(
        self,
        window: int = 20,
        *,
        r2_min: float = 0.0,
        allow_short: bool = False,
        normalize: Normalize = "price",
        confirm: Confirm = "none",
    ) -> None:
        if window < 2:
            raise ValueError(f"window must be >= 2, got {window}")
        if not 0.0 <= r2_min <= 1.0:
            raise ValueError(f"r2_min must be in [0, 1], got {r2_min}")
        self.window = int(window)
        self.r2_min = float(r2_min)
        self.allow_short = bool(allow_short)
        if confirm not in ("none", "breakout"):
            raise ValueError(f"unknown confirm={confirm!r} (expected 'none' or 'breakout')")
        self.normalize: Normalize = normalize
        self.confirm: Confirm = confirm
        self.name = (
            f"linreg_slope_{self.window}"
            + (f"_r2{self.r2_min:g}" if r2_min else "")
            + ("_breakout" if confirm == "breakout" else "")
        )

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float)
        if self.confirm == "breakout":
            return self._breakout_signals(close)
        slope = linreg_slope(close, self.window, normalize=self.normalize)
        assert isinstance(slope, pd.Series)
        ok = slope.notna()
        if self.r2_min > 0.0:
            r2 = linreg_r2(close, self.window)
            assert isinstance(r2, pd.Series)
            ok &= r2 >= self.r2_min  # NaN R² compares False → no state, i.e. flat

        long_state = (ok & (slope > 0)).fillna(False)
        long_entries = long_state & ~long_state.shift(1, fill_value=False)
        long_exits = ~long_state & long_state.shift(1, fill_value=False)
        if not self.allow_short:
            return Signal(long_entries=long_entries, long_exits=long_exits)

        short_state = (ok & (slope < 0)).fillna(False)
        return Signal(
            long_entries=long_entries,
            long_exits=long_exits,
            short_entries=short_state & ~short_state.shift(1, fill_value=False),
            short_exits=~short_state & short_state.shift(1, fill_value=False),
        )

    def _breakout_signals(self, close: pd.Series) -> Signal:
        """The breakout variant expressed in the ABC's entry/exit vocabulary.

        ``slope_breakout_state`` already returns the held state, so entries/exits are its
        transitions — the same translation the sign path does, applied to a different state."""
        state = slope_breakout_state(close, self.window, allow_short=self.allow_short)
        assert isinstance(state, pd.Series)
        long_state = state > 0
        long_entries = long_state & ~long_state.shift(1, fill_value=False)
        long_exits = ~long_state & long_state.shift(1, fill_value=False)
        if not self.allow_short:
            return Signal(long_entries=long_entries, long_exits=long_exits)
        short_state = state < 0
        return Signal(
            long_entries=long_entries,
            long_exits=long_exits,
            short_entries=short_state & ~short_state.shift(1, fill_value=False),
            short_exits=~short_state & short_state.shift(1, fill_value=False),
        )
