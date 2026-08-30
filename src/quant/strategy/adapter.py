"""Bridge the single-asset strategy world to the cross-sectional gated chokepoint.

A single-asset ``Strategy.signals(bars) -> Signal`` (entry/exit events) does not reach the
robustness gates on its own — only ``run_experiment(signal_fn, bundle, ...)`` does
(purged/embargo OOS + the four gates, then the NautilusEngine e2e gate). ``strategy_signal_fn``
compiles a ``Strategy`` into a one-column ``SignalFn`` adapter into that chokepoint.

The crucial property is **causality preservation**: the wrapped ``signal_fn`` recomputes the
strategy on the (possibly future-truncated) bars passed in *each call*, so a causal strategy
passes the truncation-invariance gate and a leaky one trips it — the strategy's own
(non-)causality propagates faithfully into the gated panel.

The multi-asset ``PortfolioStrategy.target_weights(close) -> panel`` bridge
(``portfolio_signal_fn``) moved to ``research/strategies/adapter.py`` with the rest of the
``PortfolioStrategy`` zoo (qs-6yyk.14) — it had no production consumer left in ``src``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.core.research import SignalFn
from quant.strategy.base import Signal, Strategy


def _held(entries: pd.Series, exits: pd.Series, value: float) -> pd.Series:
    """Forward-fill a sparse 0/``value`` state from entry/exit *events*.

    ``value`` on each entry bar, ``0.0`` on each exit bar, carried forward in
    between, ``0.0`` before the first event. Exits are applied *after* entries,
    so a bar that is both an entry and an exit resolves to flat (exit wins).
    """
    state = pd.Series(np.nan, index=entries.index, dtype=float)
    state = state.mask(entries.astype(bool), value)
    state = state.mask(exits.astype(bool), 0.0)  # same-bar entry+exit -> exit wins
    return state.ffill().fillna(0.0)


def position_from_signal(sig: Signal) -> pd.Series:
    """Turn entry/exit *events* into a held *position* series aligned to the signal.

    Long side is ``1.0`` from a ``long_entries`` bar until the next ``long_exits``
    bar (forward-filled), ``0.0`` when flat. When ``short_entries`` / ``short_exits``
    are present the short side is ``-1.0`` symmetrically and combined (assuming a
    bar is never simultaneously long and short). On a bar that is both an entry and
    an exit, **exit wins** (the position goes flat).
    """
    pos = _held(sig.long_entries, sig.long_exits, 1.0)
    if sig.short_entries is not None and sig.short_exits is not None:
        pos = pos + _held(sig.short_entries, sig.short_exits, -1.0)
    return pos


def strategy_signal_fn(strategy: Strategy, bars: pd.DataFrame, *, code: str) -> SignalFn:
    """Compile a single-asset ``Strategy`` into a one-column cross-sectional ``SignalFn``.

    The returned ``signal_fn(bundle)`` truncates ``bars`` to the bundle's last date,
    recomputes ``strategy.signals`` on that truncated history, converts the events to
    a held position, re-attaches the (truncated) dates as the index, and returns a
    single-column ``DataFrame`` named ``code`` reindexed to ``bundle["close"].index``.

    Recomputing from the truncated bars on every call is what makes a *causal*
    strategy pass the truncation-invariance gate: the signal on any date depends only
    on bars up to that date, so removing future bars leaves shared dates unchanged.
    """

    def signal_fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        index = bundle["close"].index
        cutoff = index.max()
        truncated = bars[bars["ts"] <= cutoff]
        pos = position_from_signal(strategy.signals(truncated))
        pos.index = pd.Index(truncated["ts"].to_numpy())
        return pos.to_frame(name=code).reindex(index).fillna(0.0)

    return signal_fn
