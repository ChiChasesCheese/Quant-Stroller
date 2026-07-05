"""WeightReplayStrategy — replay a precomputed per-name weight series as signals.

The bridge from a *portfolio-level* weights panel to the *single-instrument*
event-driven engine: one name's weight column becomes entries (its weight enters the
held region) and exits (returns to flat), so NautilusEngine can re-execute the exact
holding pattern the vectorized book assumed. ``side="long"`` (default) holds while the
weight is positive; ``side="short"`` holds while it is negative and emits short
entries/exits — so a dollar-neutral L/S book's short leg can cross the execution gate too.
"""

from __future__ import annotations

import pandas as pd

from quant.strategy.base import Signal, Strategy


class WeightReplayStrategy(Strategy):
    name = "weight_replay"

    def __init__(self, weights: pd.Series, *, side: str = "long", tol: float = 1e-12) -> None:
        if side not in ("long", "short"):
            raise ValueError(f"side must be 'long' or 'short', got {side!r}")
        self.weights = weights
        self.side = side
        self.tol = tol

    def signals(self, bars: pd.DataFrame) -> Signal:
        # engines hand bars either with a "ts" column (raw) or ts-indexed (NautilusEngine
        # after _clean_ohlc) — support both.
        ts = pd.DatetimeIndex(pd.to_datetime(bars["ts"]) if "ts" in bars.columns else bars.index)
        # tz-insensitive alignment: weight panels are usually tz-naive while engine
        # bars are UTC-aware (Nautilus requires aware timestamps) — compare on naive.
        ts_key = ts.tz_localize(None) if ts.tz is not None else ts
        widx = pd.DatetimeIndex(pd.to_datetime(self.weights.index))
        widx = widx.tz_localize(None) if widx.tz is not None else widx
        w = pd.Series(self.weights.to_numpy(), index=widx)
        aligned = w.reindex(ts_key).fillna(0.0).reset_index(drop=True)
        held = aligned < -self.tol if self.side == "short" else aligned > self.tol
        prev = held.shift(1, fill_value=False)
        entries = held & ~prev
        exits = ~held & prev
        entries.index = bars.index
        exits.index = bars.index
        if self.side == "short":
            flat = pd.Series(False, index=bars.index)
            return Signal(
                long_entries=flat.copy(),
                long_exits=flat.copy(),
                short_entries=entries,
                short_exits=exits,
            )
        return Signal(long_entries=entries, long_exits=exits)
