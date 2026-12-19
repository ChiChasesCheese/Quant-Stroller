"""TopOverlay — turn a bull-top risk state into position scaling (top escape, qs-tp0).

Bridge from the attention/flow *top-detection* states (issuance_z, search
saturation, news elasticity, …) to the position management the stack already
speaks. Drop-in ``ConstructFn`` (``(weights, bundle) -> weights``), the exact
shape of :class:`quant.macro.overlay.MacroRegimeOverlay`, so it composes with
``run_experiment(construct=...)`` and the truncation gate validates causality.

The state is a ``(dates,)`` scalar in ``[0, 1]`` (0 = risk-on, 1 = top /
stand-down) emitted *contemporaneous* — the overlay itself applies the one-bar
lag, so a top called at ``t`` can only shrink weights from ``t+1`` on.

Behavior per bar (yesterday's state ``s``):
  * scale = ``1 - max_derisk * s`` — 0 keeps the base book, 1 shrinks it by the
    full ``max_derisk`` (1.0 = flat);
  * unknown (NaN / not warmed up) -> keep the base book; the overlay only ever
    acts on a confident top read, never on a data gap.
"""

from __future__ import annotations

import pandas as pd


class TopOverlay:
    def __init__(self, state: pd.Series, *, max_derisk: float = 1.0) -> None:
        self.state = state
        self.max_derisk = float(max_derisk)

    def __call__(
        self, weights: pd.DataFrame, bundle: dict[str, pd.DataFrame] | None = None
    ) -> pd.DataFrame:
        return self.apply(weights, bundle)

    def apply(
        self, weights: pd.DataFrame, bundle: dict[str, pd.DataFrame] | None = None
    ) -> pd.DataFrame:
        # Align the contemporaneous state onto the weight index carrying the
        # last emitted read forward (union first so off-grid emission dates
        # still count), then lag one bar: a top called at t acts from t+1.
        # Unknown (NaN / warmup) -> risk-on (state 0).
        union = self.state.index.union(weights.index)
        aligned = self.state.reindex(union).ffill().reindex(weights.index)
        effective = aligned.shift(1).clip(0.0, 1.0).fillna(0.0)
        scale = 1.0 - self.max_derisk * effective
        return weights.multiply(scale, axis=0)
