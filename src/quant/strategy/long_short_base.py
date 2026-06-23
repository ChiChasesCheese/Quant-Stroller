"""Base class for multi-asset long-short target-weight strategies.

PortfolioStrategy requires row-sums in [0, 1] (long-only). FX / pair-trading
strategies are inherently symmetric and need negative weights. This sister
ABC removes the non-negativity constraint and requires sum(|w|) ≤
``max_gross_leverage`` instead.

Contract: ``target_weights(close) -> DataFrame`` returns a frame where each
row has ``abs().sum() ≤ max_gross_leverage`` (default 1.0 — fully invested,
no leverage). Engines apply the standard one-bar shift for causality, so the
strategy may compute weights from the *full* close panel using only
backward-looking operations.

Sign convention: positive = long, negative = short. A row of ``[0.5, -0.5,
0]`` is 50% long asset 1, 50% short asset 2, no position in asset 3, gross
exposure 1.0, net exposure 0.0 (market-neutral).
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd


class LongShortStrategy(ABC):
    name: str = "long_short_strategy"
    max_gross_leverage: float = 1.0

    @abstractmethod
    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        """Compute signed fractional allocation per asset at each bar.

        Args:
            close: wide (ts x asset) close price panel. Leading NaNs allowed
                for assets that did not yet trade; the strategy must tolerate
                them and emit 0 weight in NaN regions.

        Returns:
            Same shape as ``close``. Each row's ``abs().sum()`` must be
            ≤ ``max_gross_leverage``. Positive = long, negative = short,
            zero / NaN = flat. NaNs are treated as 0 by the engine.
        """
