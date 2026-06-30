"""Bridge the strategy worlds to the cross-sectional gated chokepoint.

The repo expresses a trading idea two ways outside the chokepoint: a single-asset
``Strategy.signals(bars) -> Signal`` (entry/exit events) and a multi-asset
``PortfolioStrategy.target_weights(close) -> panel`` (a date x asset weight book). Neither
reaches the robustness gates on its own — only ``run_experiment(signal_fn, bundle, ...)``
does (purged/embargo OOS + the four gates, then the NautilusEngine e2e gate). Each strategy
interface therefore needs an adapter into a ``SignalFn``.

``strategy_signal_fn`` compiles a single-asset ``Strategy`` into a one-column ``SignalFn``;
``portfolio_signal_fn`` compiles a multi-asset ``PortfolioStrategy`` into the whole-book one.
The crucial property is **causality preservation**: each wrapped ``signal_fn`` recomputes the
strategy on the (possibly future-truncated) bars passed in *each call*, so a causal strategy
(e.g. ``bb_reversion``) passes the truncation-invariance gate and a leaky one trips it — the
strategy's own (non-)causality propagates faithfully into the gated panel.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.engine import SignalFn
from quant.strategy.base import Signal, Strategy
from quant.strategy.portfolio_base import PortfolioStrategy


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


def portfolio_signal_fn(strategy: PortfolioStrategy) -> SignalFn:
    """Compile a multi-asset ``PortfolioStrategy`` into the cross-sectional ``SignalFn``.

    A ``PortfolioStrategy`` already emits a (date x asset) target-weight panel from a close
    panel, so the bridge is direct: recompute ``target_weights`` on the bundle's close each
    call. Because the truncation-invariance gate calls the returned ``signal_fn`` with a
    future-truncated bundle, a causal strategy (backward-looking ``rolling`` / ``ewm`` /
    positive-window ``pct_change`` only) yields identical weights on shared dates and passes
    the gate; a look-ahead one trips it. The panel is reindexed to ``bundle["close"]`` so it
    aligns with whatever (full or truncated) window the harness passes.
    """

    def signal_fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        weights = strategy.target_weights(close)
        return weights.reindex(index=close.index, columns=close.columns)

    return signal_fn
