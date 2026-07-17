from __future__ import annotations

import pandas as pd

from quant.experiment.splits import purged_embargo_split


def test_splits_are_expanding_and_disjoint() -> None:
    idx = pd.date_range("2020-01-01", periods=600, freq="B", tz="UTC")
    folds = purged_embargo_split(idx, n_folds=5, embargo=10)
    assert len(folds) == 5
    for train, test in folds:
        assert train.max() < test.min()  # train strictly before test
        assert len(train.intersection(test)) == 0


def test_embargo_gap_enforced() -> None:
    idx = pd.date_range("2020-01-01", periods=600, freq="B", tz="UTC")
    train, test = purged_embargo_split(idx, n_folds=5, embargo=10)[2]
    gap = idx.get_loc(test.min()) - idx.get_loc(train.max())
    assert gap > 10  # at least embargo rows purged between train end and test start
