"""Purged + embargoed cross-validation (López de Prado), keyed on a date index.

Two flavours:

- ``purged_embargo_split`` — a single expanding walk-forward path (train grows, each test
  fold tiles the back of the series).
- ``combinatorial_purged_split`` — Combinatorial Purged CV (AFML ch.12): every way of
  choosing ``k`` of ``N`` contiguous groups as the test set, each purged + embargoed, so the
  OOS estimate becomes a *distribution* over ``C(N-1, k-1)`` reconstructed paths rather than
  one fragile number — the input PBO / Deflated-Sharpe really want.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import combinations

import numpy as np
import pandas as pd


def purged_embargo_split(
    index: pd.DatetimeIndex, *, n_folds: int = 5, embargo: int
) -> list[tuple[pd.DatetimeIndex, pd.DatetimeIndex]]:
    """Expanding train window, each followed by an embargo gap, then a test fold.

    The test folds tile the back portion of the series; the ``embargo`` rows immediately
    before a test fold are purged from its training set so trailing-window features
    can't straddle the boundary."""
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


def n_backtest_paths(n_groups: int, n_test_groups: int) -> int:
    """Number of full out-of-sample paths CPCV reconstructs: ``C(N,k)·k/N = C(N-1, k-1)``.

    Each of the ``C(N,k)`` splits tests ``k`` groups; spreading those test groups back over
    the ``N`` positions yields this many distinct end-to-end OOS sequences. ``k=1`` collapses
    to a single path (ordinary leave-one-group-out k-fold)."""
    return math.comb(n_groups - 1, n_test_groups - 1)


@dataclass(frozen=True)
class CombinatorialSplit:
    """One CPCV split: a purged/embargoed ``train`` index, the ``test`` index, and the
    indices of the contiguous groups that make up the test set (so callers can stitch the
    per-split OOS predictions back into the ``C(N-1, k-1)`` backtest paths)."""

    train: pd.DatetimeIndex
    test: pd.DatetimeIndex
    test_groups: tuple[int, ...]


def combinatorial_purged_split(
    index: pd.DatetimeIndex, *, n_groups: int = 6, n_test_groups: int = 2, embargo: int
) -> list[CombinatorialSplit]:
    """Combinatorial Purged Cross-Validation (López de Prado, AFML ch.12).

    Partition ``index`` into ``n_groups`` contiguous groups, then for *every* choice of
    ``n_test_groups`` of them as the test set (``C(N,k)`` splits) train on the rest. Around
    each test block ``embargo`` rows on both sides are purged from training, so a trailing
    feature or a forward label can't straddle the train/test boundary. Returns one
    :class:`CombinatorialSplit` per combination; reassembling the per-split OOS results gives
    the ``C(N-1, k-1)`` paths a robust PBO / DSR estimate is built on."""
    if n_test_groups >= n_groups:
        raise ValueError(f"n_test_groups ({n_test_groups}) must be < n_groups ({n_groups})")
    n = len(index)
    group_pos = np.array_split(np.arange(n), n_groups)
    splits: list[CombinatorialSplit] = []
    for combo in combinations(range(n_groups), n_test_groups):
        test_pos = np.concatenate([group_pos[g] for g in combo])
        banned = np.zeros(n, dtype=bool)
        banned[test_pos] = True
        if embargo > 0:
            dilated = banned.copy()
            for shift in range(1, embargo + 1):
                dilated[shift:] |= banned[:-shift]  # purge the rows after each test block
                dilated[:-shift] |= banned[shift:]  # ...and before it
            banned = dilated
        train_pos = np.where(~banned)[0]
        splits.append(
            CombinatorialSplit(
                train=index[train_pos],
                test=index[np.sort(test_pos)],
                test_groups=combo,
            )
        )
    return splits


def reconstruct_cpcv_paths(
    index: pd.DatetimeIndex,
    splits: list[CombinatorialSplit],
    oos_by_split: list[pd.Series],
) -> list[pd.Series]:
    """Stitch per-split OOS pieces into the ``C(N-1, k-1)`` CPCV backtest paths (AFML ch.12).

    ``combinatorial_purged_split`` returns the splits; running a strategy through each gives one
    out-of-sample series per split (``oos_by_split``, parallel to ``splits``, each indexed by that
    split's ``test`` dates). Each contiguous group is tested in exactly ``C(N-1, k-1)`` splits, so
    assigning the j-th of those splits to path j — for every group — yields that many distinct
    full-timeline paths, each covering the whole sample exactly once. The spread of a metric (e.g.
    Sharpe) across the returned paths is the distribution a robust PBO / Deflated Sharpe wants,
    instead of a single fragile number."""
    n_groups = 1 + max(g for s in splits for g in s.test_groups)
    group_dates = [index[pos] for pos in np.array_split(np.arange(len(index)), n_groups)]
    # for each group, the splits that tested it (in split order) — each list has length C(N-1,k-1)
    splits_of = [[i for i, s in enumerate(splits) if g in s.test_groups] for g in range(n_groups)]
    n_paths = len(splits_of[0])
    paths: list[pd.Series] = []
    for j in range(n_paths):
        pieces = [oos_by_split[splits_of[g][j]].reindex(group_dates[g]) for g in range(n_groups)]
        paths.append(pd.concat(pieces).sort_index())
    return paths
