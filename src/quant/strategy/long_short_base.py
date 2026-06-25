"""Base class for cross-sectional, *long-short* dollar-neutral strategies.

The existing ``PortfolioStrategy`` ABC constrains weights to ``[0, 1]`` per row
(long-only with optional cash) which is correct for the procyclical sleeves on
``main`` but cannot express the cross-sectional FX / equity factors that need
to short the top quantile against a long bottom quantile. ``LongShortStrategy``
relaxes the constraint to: each row sums to ``0`` (dollar-neutral) and
``abs(weights).sum() <= 1.0`` (gross exposure capped at 100%).

This is intentionally a *thin* contract: like ``PortfolioStrategy``, it leaves
shifting and PnL accumulation to the consumer. The consumer (a research
harness or the future ``LongShortEngine``) is responsible for the strict
causality shift before computing returns — strategies must compute weights
from the *full* close panel using only backward-looking operations.

A subclass that returns row-sums not equal to zero, or gross > 1.0, is
contract-violating and should be caught in the strategy's own unit tests.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd


class LongShortStrategy(ABC):
    name: str = "long_short_strategy"

    @abstractmethod
    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        """Compute dollar-neutral target weights per asset at each bar.

        Args:
            close: wide (ts by asset) close-price panel. May contain leading
                NaNs (assets that joined the panel later) and arbitrary
                interior NaNs (blanked-out windows such as a peg episode);
                the strategy must tolerate these.

        Returns:
            Same shape as ``close``. Each row sums to ``0`` (dollar-neutral)
            and ``abs(weights).sum() <= 1.0`` (gross 100% max). Pre-warmup
            rows are all-zero. NaN entries are treated as 0 by consumers.
        """
