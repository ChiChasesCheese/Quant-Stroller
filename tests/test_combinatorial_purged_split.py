"""Tests-as-spec for Combinatorial Purged Cross-Validation (López de Prado, AFML ch.12).

CPCV partitions the series into N groups, then for every way of choosing k of them as the
test set (C(N,k) splits) trains on the rest — purged + embargoed around each test block.
Unlike a single walk-forward path it reconstructs C(N-1,k-1) full out-of-sample paths, so
the OOS Sharpe becomes a *distribution* (the input PBO/DSR want), not one fragile number.
"""

from __future__ import annotations

import math
from itertools import combinations

import numpy as np
import pandas as pd

from quant.experiment.splits import (
    CombinatorialSplit,
    combinatorial_purged_split,
    n_backtest_paths,
)


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="D")


def test_path_count_formula() -> None:
    # number of backtest paths = C(N,k)*k/N = C(N-1, k-1)
    assert n_backtest_paths(6, 2) == math.comb(5, 1) == 5
    assert n_backtest_paths(10, 3) == math.comb(9, 2) == 36
    assert n_backtest_paths(5, 1) == 1  # leave-one-out -> a single path (plain k-fold)


def test_number_of_splits_is_n_choose_k() -> None:
    splits = combinatorial_purged_split(_idx(60), n_groups=6, n_test_groups=2, embargo=0)
    assert len(splits) == math.comb(6, 2) == 15


def test_train_and_test_are_disjoint() -> None:
    splits = combinatorial_purged_split(_idx(60), n_groups=6, n_test_groups=2, embargo=3)
    for s in splits:
        assert isinstance(s, CombinatorialSplit)
        assert set(s.train).isdisjoint(set(s.test))


def test_embargo_opens_a_gap_around_every_test_block() -> None:
    embargo = 4
    splits = combinatorial_purged_split(_idx(60), n_groups=6, n_test_groups=2, embargo=embargo)
    for s in splits:
        train_pos = np.searchsorted(_idx(60), s.train)
        test_pos = np.searchsorted(_idx(60), s.test)
        # no training row may sit within `embargo` of any test row
        for tp in train_pos:
            assert np.min(np.abs(test_pos - tp)) > embargo


def test_test_set_is_exactly_the_chosen_groups() -> None:
    n, n_groups = 60, 6
    splits = combinatorial_purged_split(_idx(n), n_groups=n_groups, n_test_groups=2, embargo=0)
    groups = np.array_split(np.arange(n), n_groups)
    for s in splits:
        expected = np.concatenate([groups[g] for g in s.test_groups])
        test_pos = np.searchsorted(_idx(n), s.test)
        assert np.array_equal(np.sort(test_pos), np.sort(expected))


def test_every_group_is_tested_in_exactly_c_n_minus_1_k_minus_1_splits() -> None:
    n_groups, k = 6, 2
    splits = combinatorial_purged_split(_idx(60), n_groups=n_groups, n_test_groups=k, embargo=0)
    counts = {g: 0 for g in range(n_groups)}
    for s in splits:
        for g in s.test_groups:
            counts[g] += 1
    assert all(c == math.comb(n_groups - 1, k - 1) for c in counts.values())


def test_test_groups_cover_the_whole_series_with_no_embargo() -> None:
    n, n_groups = 60, 6
    splits = combinatorial_purged_split(_idx(n), n_groups=n_groups, n_test_groups=2, embargo=0)
    covered = set()
    for s in splits:
        covered |= set(np.searchsorted(_idx(n), s.test))
    assert covered == set(range(n))


def test_chosen_group_combinations_are_unique_and_complete() -> None:
    n_groups, k = 6, 2
    splits = combinatorial_purged_split(_idx(60), n_groups=n_groups, n_test_groups=k, embargo=0)
    seen = {s.test_groups for s in splits}
    assert seen == set(combinations(range(n_groups), k))


def test_k_must_be_smaller_than_n_groups() -> None:
    try:
        combinatorial_purged_split(_idx(60), n_groups=4, n_test_groups=4, embargo=0)
    except ValueError:
        return
    raise AssertionError("expected ValueError when n_test_groups >= n_groups")
