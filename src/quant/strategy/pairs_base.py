"""Abstract base class for two-asset, dollar-neutral pairs strategies.

Why a new ABC and not ``PortfolioStrategy``
-------------------------------------------
``PortfolioStrategy`` is documented as long-only — its docstring says
"each row sums to something in ``[0, 1]``". Pairs trading is the
opposite: each row sums to **zero** (dollar-neutral), individual entries
flip sign, and the position itself is a *spread* not a basket weight.
Trying to fold this into the long-only abstraction would either pollute
that contract or hide the long-short nature behind opaque coding tricks.

Contract
--------
``target_weights(close)`` takes a *two-column* close panel (the two legs
of the pair) and returns a same-shape DataFrame where:

  - each row sums to (approximately) 0 — gross is implied = |w_a| + |w_b|
  - sign indicates direction: positive = long that leg, negative = short
  - magnitudes can exceed 1 in aggregate (gross exposure = 2 when fully
    spread-long or spread-short with a unit-beta hedge ratio)
  - NaN rows are treated as "flat" by downstream engines

The engine that runs a ``PairsStrategy`` must handle shorts, fees on
both legs, and dollar-neutral PnL accounting. See
``research/coint_pairs_backtest.py`` for the reference implementation
used by the cointegration pairs research note.

The two columns *should* be price series in compatible quote currency
(e.g., both USD-quoted FX, both USD-denominated equity prices). Mixing
units (e.g., one in cents, one in dollars) makes the OLS hedge ratio
meaningless. Callers are responsible for unit normalization upstream;
the ABC doesn't enforce it because doing so cleanly requires market
metadata the abstraction shouldn't know about.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd


class PairsStrategy(ABC):
    name: str = "pairs_strategy"

    @abstractmethod
    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        """Compute dollar-neutral target weights for a two-leg price panel.

        Args:
            close: (ts x 2) DataFrame of close prices. The first column is
                leg A (the hedge / numeraire), the second is leg B. Must
                contain exactly two columns; the ABC does not enforce a
                column-name convention because pairs are user-defined.
                Leading NaNs (asset not yet listed) are permitted; the
                strategy must not generate signals in regions where either
                leg is NaN.

        Returns:
            (ts x 2) DataFrame with the same index/columns as ``close``.
            Each row sums to (approximately) 0; magnitudes encode position
            size and direction. Rows where no position is held are 0/0.
        """
