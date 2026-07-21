"""Neutral research contracts shared by strategy / backtest / experiment.

``SignalFn`` and ``purged_embargo_split`` used to live in consumer packages
(``backtest.engine`` / ``experiment.splits``), which created real import cycles:
strategy→backtest for the type alias, and backtest→experiment (lazy) for the
walk-forward splitter. Both belong on the foundation tier so engines and
adapters remain thin consumers.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd

SignalFn = Callable[[dict[str, pd.DataFrame]], pd.DataFrame]


def purged_embargo_split(
    index: pd.DatetimeIndex, *, n_folds: int = 5, embargo: int
) -> list[tuple[pd.DatetimeIndex, pd.DatetimeIndex]]:
    """Expanding train window, each followed by an embargo gap, then a test fold.

    The test folds tile the back portion of the series; the ``embargo`` rows immediately
    before a test fold are purged from its training set so trailing-window features
    can't straddle the boundary.
    """
    n = len(index)
    test_starts = np.linspace(n // 2, n, n_folds + 1, dtype=int)
    folds: list[tuple[pd.DatetimeIndex, pd.DatetimeIndex]] = []
    for i in range(n_folds):
        lo, hi = int(test_starts[i]), int(test_starts[i + 1])
        test = index[lo:hi]
        train_end = max(lo - embargo, 0)
        train = index[:train_end]
        if len(train) and len(test):
            folds.append((train, test))
    return folds
