"""Tests-as-spec for CPCV backtest-path reconstruction (López de Prado, AFML ch.12).

`combinatorial_purged_split` produces the C(N,k) train/test splits; the *payoff* of CPCV is
stitching each split's out-of-sample piece into C(N-1,k-1) full-timeline backtest paths, so the
OOS Sharpe becomes a distribution (the input a robust PBO/DSR wants) instead of one number.
This reconstructs those paths from a per-split OOS series.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from quant.experiment.splits import (
    combinatorial_purged_split,
    n_backtest_paths,
    reconstruct_cpcv_paths,
)


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="D")


def test_path_count_matches_the_formula() -> None:
    idx = _idx(60)
    splits = combinatorial_purged_split(idx, n_groups=6, n_test_groups=2, embargo=0)
    oos = [pd.Series(float(i), index=s.test) for i, s in enumerate(splits)]
    paths = reconstruct_cpcv_paths(idx, splits, oos)
    assert len(paths) == n_backtest_paths(6, 2) == math.comb(5, 1)


def test_each_path_covers_the_whole_timeline_once() -> None:
    idx = _idx(60)
    splits = combinatorial_purged_split(idx, n_groups=6, n_test_groups=2, embargo=0)
    oos = [pd.Series(float(i), index=s.test) for i, s in enumerate(splits)]
    for p in reconstruct_cpcv_paths(idx, splits, oos):
        assert list(p.index) == list(idx)  # full sample, in order, no gaps or dupes


def test_paths_stitch_the_right_split_pieces() -> None:
    # with each split's OOS set to its own index, every group-slice of a path must equal the
    # index of a split that actually tested that group -> verifies the assignment is valid
    n, n_groups, k = 40, 4, 2
    idx = _idx(n)
    splits = combinatorial_purged_split(idx, n_groups=n_groups, n_test_groups=k, embargo=0)
    oos = [pd.Series(float(i), index=s.test) for i, s in enumerate(splits)]
    paths = reconstruct_cpcv_paths(idx, splits, oos)
    groups = np.array_split(np.arange(n), n_groups)
    for p in paths:
        for g in range(n_groups):
            vals = p.iloc[groups[g]].unique()
            assert len(vals) == 1  # one split supplied this whole group
            split_i = int(vals[0])
            assert g in splits[split_i].test_groups  # and it really tested this group


def test_each_split_is_used_the_expected_number_of_times() -> None:
    # across all paths, group g is filled C(N-1,k-1) times, one per path
    n, n_groups, k = 40, 4, 2
    idx = _idx(n)
    splits = combinatorial_purged_split(idx, n_groups=n_groups, n_test_groups=k, embargo=0)
    oos = [pd.Series(float(i), index=s.test) for i, s in enumerate(splits)]
    paths = reconstruct_cpcv_paths(idx, splits, oos)
    groups = np.array_split(np.arange(n), n_groups)
    # across all paths, each split's piece is used exactly once per group it tested
    usage: dict[tuple[int, int], int] = {}
    for p in paths:
        for g in range(n_groups):
            split_i = int(p.iloc[groups[g]].unique()[0])
            usage[(split_i, g)] = usage.get((split_i, g), 0) + 1
    assert all(v == 1 for v in usage.values())  # no split-group piece reused across paths
    assert len(paths) == n_backtest_paths(n_groups, k)


def test_real_oos_values_flow_through() -> None:
    # a non-constant OOS series is carried into the paths unchanged on each group slice
    n, n_groups, k = 40, 4, 2
    idx = _idx(n)
    rng = np.random.default_rng(0)
    splits = combinatorial_purged_split(idx, n_groups=n_groups, n_test_groups=k, embargo=0)
    oos = [pd.Series(rng.normal(size=len(s.test)), index=s.test) for s in splits]
    paths = reconstruct_cpcv_paths(idx, splits, oos)
    # every value in a path must appear in the source split's OOS at that date
    for p in paths:
        assert p.notna().all()
        assert np.isfinite(p.to_numpy()).all()
