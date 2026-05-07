"""Out-of-sample evaluation helpers.

A backtest's Sharpe on its own calibration sample is nearly meaningless — any
strategy with enough free parameters can hit arbitrary in-sample numbers. The
question that matters is *did the edge survive out of sample*.

This module provides the two patterns we use:

1. **Train/test split** — single cut along time axis. Cheap sanity check.
   Hyperparameters are tuned on TRAIN, numbers reported on TEST. Never peek
   at TEST during tuning.

2. **Walk-forward (rolling) validation** — more rigorous. Repeatedly:
     [ train period ]  [ embargo ]  [ test period ]
     slide forward by `step` and repeat. Every TEST period is OOS relative
     to its immediately preceding TRAIN, so we collect a *distribution* of
     OOS Sharpes, not a single number. A strategy whose median OOS Sharpe is
     > 1 across a dozen windows is much more believable than one whose
     full-sample Sharpe is 3.

The ``embargo`` parameter creates a small gap between train end and test start.
Necessary when features use a lookback window (e.g. 28-day momentum): without
an embargo, the first test sample's label touches the last training sample,
leaking information. Set ``embargo = max_feature_lookback``.

Neither helper re-fits the strategy per window; they just yield (train, test)
frames. Rolling re-optimization is a separate concern and belongs in
hyperopt code, not here.
"""

from __future__ import annotations

from collections.abc import Iterator

import pandas as pd


def train_test_split(
    bars: pd.DataFrame, ratio: float = 0.7, embargo: int = 0
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split ``bars`` into train / test by time.

    Args:
        bars: DataFrame with a monotonically-increasing ``ts`` column (or index).
        ratio: fraction of rows in train (0 < ratio < 1).
        embargo: number of rows to drop at the start of test, to prevent
            feature-window overlap with train. Use your strategy's longest
            lookback.

    Returns:
        (train, test) with disjoint, contiguous rows.
    """
    if not 0 < ratio < 1:
        raise ValueError(f"ratio must be in (0,1), got {ratio}")
    n = len(bars)
    split = int(n * ratio)
    train = bars.iloc[:split].reset_index(drop=True)
    test = bars.iloc[split + embargo :].reset_index(drop=True)
    return train, test


def walk_forward(
    bars: pd.DataFrame,
    train_size: int,
    test_size: int,
    step: int | None = None,
    embargo: int = 0,
) -> Iterator[tuple[pd.DataFrame, pd.DataFrame]]:
    """Yield successive (train, test) windows.

    Each test window is non-overlapping with its immediately prior train window
    (embargo rows skipped between). Test windows themselves are non-overlapping
    by default (``step = test_size``), so concatenating all test windows gives
    a single contiguous OOS stream.

    Args:
        bars: Full-sample DataFrame, time-ordered.
        train_size: rows in each train window.
        test_size: rows in each test window.
        step: advance per iteration. Defaults to ``test_size`` (non-overlapping).
        embargo: rows between train-end and test-start.

    Yields:
        (train, test) DataFrames per window. Each is already ``reset_index``ed.

    Raises:
        ValueError: if the dataset is shorter than one train+embargo+test block.
    """
    if train_size <= 0 or test_size <= 0:
        raise ValueError("train_size and test_size must be positive")
    step = step or test_size
    n = len(bars)
    if train_size + embargo + test_size > n:
        raise ValueError(
            f"bars too short: need {train_size + embargo + test_size} rows, got {n}"
        )
    start = 0
    while start + train_size + embargo + test_size <= n:
        train = bars.iloc[start : start + train_size].reset_index(drop=True)
        test = bars.iloc[
            start + train_size + embargo : start + train_size + embargo + test_size
        ].reset_index(drop=True)
        yield train, test
        start += step


def walk_forward_wide(
    close: pd.DataFrame,
    train_size: int,
    test_size: int,
    step: int | None = None,
    embargo: int = 0,
) -> Iterator[tuple[pd.DataFrame, pd.DataFrame]]:
    """Same as ``walk_forward`` but for a wide (timestamp x asset) close matrix.

    Cross-sectional strategies live on a wide panel, so we slice by index.
    """
    if train_size <= 0 or test_size <= 0:
        raise ValueError("train_size and test_size must be positive")
    step = step or test_size
    n = len(close)
    if train_size + embargo + test_size > n:
        raise ValueError(
            f"panel too short: need {train_size + embargo + test_size} rows, got {n}"
        )
    start = 0
    while start + train_size + embargo + test_size <= n:
        train = close.iloc[start : start + train_size]
        test = close.iloc[
            start + train_size + embargo : start + train_size + embargo + test_size
        ]
        yield train, test
        start += step
