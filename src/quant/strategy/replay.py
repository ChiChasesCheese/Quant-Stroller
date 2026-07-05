"""WeightReplayStrategy — replay a precomputed per-name weight series as signals.

The bridge from a *portfolio-level* weights panel to the *single-instrument*
event-driven engine: one name's weight column becomes long entries (weight turns
positive) and exits (weight returns to <= 0), so NautilusEngine can re-execute the
exact holding pattern the vectorized book assumed. Long side only — the sampled
e2e fidelity check runs per long leg; short legs need the engine's short path.
"""

from __future__ import annotations

import pandas as pd

from quant.strategy.base import Signal, Strategy


class WeightReplayStrategy(Strategy):
    name = "weight_replay"

    def __init__(self, weights: pd.Series, *, tol: float = 1e-12) -> None:
        self.weights = weights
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
        held = aligned > self.tol
        prev = held.shift(1, fill_value=False)
        entries = held & ~prev
        exits = ~held & prev
        entries.index = bars.index
        exits.index = bars.index
        return Signal(long_entries=entries, long_exits=exits)
