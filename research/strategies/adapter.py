"""Bridge the (retired) ``PortfolioStrategy`` world into the cross-sectional gated chokepoint.

Split out of ``quant.strategy.adapter`` (qs-6yyk.14): the multi-asset
``PortfolioStrategy.target_weights(close) -> panel`` bridge had no production consumer left in
``src`` once the ``PortfolioStrategy`` zoo itself moved to ``research/strategies/`` — its only
consumer was the ``PortfolioStrategy``-bridge test path. ``strategy_signal_fn`` /
``position_from_signal`` (the single-asset ``Strategy`` -> ``SignalFn`` path, sma_crossover's
path) stayed in ``quant.strategy.adapter``.

Same causality-preservation property as the kept adapter: the wrapped ``signal_fn`` recomputes
``target_weights`` on the bundle's close *each call*, so a causal strategy (backward-looking
``rolling`` / ``ewm`` / positive-window ``pct_change`` only) passes the truncation-invariance
gate and a look-ahead one trips it.
"""

from __future__ import annotations

import pandas as pd

from quant.core.research import SignalFn
from research.strategies.portfolio_base import PortfolioStrategy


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
