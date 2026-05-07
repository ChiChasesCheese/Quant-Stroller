"""Base class for multi-asset, target-weight strategies.

Contract: ``target_weights(close) -> DataFrame`` must return a frame where
each row sums to ≤ 1.0 (long-only; leverage not supported), aligned to the
input's index and columns. The engine handles causal shifting, so strategies
should compute weights from the *full* close panel using only backward-looking
operations (``rolling``, ``ewm``, ``pct_change`` with positive window) and
**never** peek at future bars.

A strategy that writes ``close.iloc[t+1]`` or forward-fills from the right
is look-ahead. A strategy that uses ``close.rolling(N).mean()`` is safe.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd


class PortfolioStrategy(ABC):
    name: str = "portfolio_strategy"

    @abstractmethod
    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        """Compute desired fractional allocation per asset at each bar.

        Args:
            close: wide (ts × asset) close price panel. May contain leading
                NaNs for assets not yet listed — the strategy must tolerate
                these (``.notna()`` masks, ``.dropna()`` inside rankings).

        Returns:
            Same shape as ``close``. Each row sums to something in ``[0, 1]``;
            row < 1 implies cash allocation. NaNs are treated as 0 by the engine.
        """
