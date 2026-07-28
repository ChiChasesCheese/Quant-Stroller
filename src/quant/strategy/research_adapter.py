"""research_adapter -- make a research signal conform to the book contract by default.

The registry and the seal make a non-conforming book unrunnable. Necessary, but still a WALL:
research gets written in one shape and must be REWRITTEN to trade, and that rewrite is where
tonight's divergence came from -- the live strategy was a second implementation, and nothing
made it agree with the first. A better shape is a road, not a wall: research that was already
causal becomes a tradable book with no rewriting, so there is nothing to diverge.

The two shapes differ for a real reason::

    research   SignalFn = (bundle) -> DataFrame          # whole history at once, vectorised
    execution  WeightFn = (panel, asof, field) -> dict   # one moment, structurally causal

The research form CAN see the future -- a ``shift(-1)`` is invisible in its shape. The
execution form structurally cannot. So :func:`as_weight_fn` does not merely reshape: it feeds
the research function only history and takes the last row, which means a peeking signal
produces DIFFERENT values through this adapter than it did in research.

That difference is not a nuisance to smooth over, it is the finding. :func:`assert_causal`
surfaces it, because a strategy trading a signal nobody measured is precisely what the whole
contract exists to prevent.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import pandas as pd

#: A research signal: whole bundle in, a (date x name) score frame out.
SignalFn = Callable[[dict[str, pd.DataFrame]], pd.DataFrame]

#: Rows required before a signal is trusted. Below this the adapter returns ``None`` (keep
#: current targets) rather than a selection made from almost no history.
MIN_ROWS = 30


def as_weight_fn(
    signal: SignalFn, *, top_n: int = 5, field: str = "close", min_rows: int = MIN_ROWS
) -> Callable[[Mapping[str, pd.DataFrame], pd.Timestamp, str], dict[str, float] | None]:
    """Turn a research signal into a book's ``target_weights`` -- no rewriting.

    The adapter slices the bundle to ``asof`` before calling ``signal``, so the execution form
    is causal BY CONSTRUCTION rather than by the author remembering. Equal-weights the top
    ``top_n`` names by score.

    Returns ``None`` during warm-up, which a book reads as "keep current targets" -- distinct
    from ``{}``, which flattens. Collapsing those makes a cold start look like a sell signal."""

    def weight_fn(
        panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, mark: str
    ) -> dict[str, float] | None:
        sliced = {k: v.loc[:asof] for k, v in panel.items()}
        base = sliced.get(field)
        if base is None or len(base) < min_rows:
            return None
        scores = signal(dict(sliced))
        if scores.empty:
            return None
        row = scores.iloc[-1].dropna()
        if row.empty:
            return None
        winners = row.nlargest(min(top_n, len(row))).index
        w = 1.0 / len(winners)
        return {str(c): (w if c in winners else 0.0) for c in base.columns}

    return weight_fn


def assert_causal(
    signal: SignalFn,
    bundle: dict[str, pd.DataFrame],
    *,
    field: str = "close",
    probes: int = 5,
    tol: float = 1e-9,
) -> None:
    """Raise if ``signal`` reads data it would not have had at the time.

    Method: compute the signal on the full history, then recompute it on history truncated at
    several past dates, and compare the row for that date. A causal signal gives the same
    answer both ways; one that peeks does not, because the future it read is gone.

    This is the only check that distinguishes "reshaped for execution" from "changed by being
    reshaped" -- and a signal that changes is not the one the research measured, however good
    its backtest looked."""
    full = signal(dict(bundle))
    base = bundle[field]
    if full.empty or len(base) < MIN_ROWS + probes:
        raise ValueError("not enough history to probe causality honestly")

    positions = [len(base) - 1 - k for k in range(1, probes + 1)]
    for pos in positions:
        asof = base.index[pos]
        truncated = {k: v.loc[:asof] for k, v in bundle.items()}
        partial = signal(truncated)
        if partial.empty or asof not in partial.index or asof not in full.index:
            continue
        a = partial.loc[asof].astype(float)
        b = full.loc[asof].reindex(a.index).astype(float)
        diff = float((a - b).abs().max(skipna=True))
        if diff > tol:
            raise ValueError(
                f"signal is not causal: on {asof.date()} it returns a different value when "
                f"given only history (max diff {diff:.3g}). Something in it reads the future — "
                f"a shift(-1), a full-sample fit, or a normalisation over the whole panel. The "
                f"backtest measured a signal the live path can never reproduce."
            )


def causal_book_weights(
    signal: SignalFn, bundle: dict[str, pd.DataFrame], *, top_n: int = 5, field: str = "close"
) -> Any:
    """Check causality, then hand back a conforming weight function.

    One call, so the safe path is also the short one -- a check that has to be remembered
    separately is a check that eventually is not."""
    assert_causal(signal, bundle, field=field)
    return as_weight_fn(signal, top_n=top_n, field=field)
