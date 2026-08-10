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

import pandas as pd

from quant.alpha.linreg_slope import Normalize, linreg_r2, linreg_slope
from quant.strategy.base import Signal, Strategy


class LinregSlopeStrategy(Strategy):
    """Long while the rolling OLS slope is positive; optionally short while negative."""

    def __init__(
        self,
        window: int = 20,
        *,
        r2_min: float = 0.0,
        allow_short: bool = False,
        normalize: Normalize = "price",
    ) -> None:
        if window < 2:
            raise ValueError(f"window must be >= 2, got {window}")
        if not 0.0 <= r2_min <= 1.0:
            raise ValueError(f"r2_min must be in [0, 1], got {r2_min}")
        self.window = int(window)
        self.r2_min = float(r2_min)
        self.allow_short = bool(allow_short)
        self.normalize: Normalize = normalize
        self.name = f"linreg_slope_{self.window}" + (f"_r2{self.r2_min:g}" if r2_min else "")

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float)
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
