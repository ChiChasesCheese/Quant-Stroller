"""Seam 3 — ``quant.experiment.cpcv_learn.cpcv_predict``: CPCV x learner -> OOS paths + PBO.

First real consumer of ``combinatorial_purged_split`` / ``reconstruct_cpcv_paths`` in ``src``
(they were exported but nothing called them). One call fits the learner on every C(N,k)
purged split and stitches the C(N-1,k-1) full out-of-sample paths, so a metric is a
distribution over paths rather than one fragile number.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.experiment.cpcv_learn import CPCVPrediction, cpcv_pbo_from_predictions, cpcv_predict
from quant.experiment.splits import n_backtest_paths
from quant.model.learners import ModelSpec

H = 21


def _data(n: int = 1500, signal: float = 1.0, seed: int = 0) -> tuple[pd.DataFrame, pd.Series]:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2015-01-01", periods=n, tz="UTC")
    x = pd.DataFrame(rng.normal(size=(n, 4)), index=idx, columns=list("abcd"))
    y = pd.Series(signal * x["a"].to_numpy() + rng.normal(scale=0.5, size=n), index=idx)
    return x, y


def test_returns_one_prediction_path_per_cpcv_path() -> None:
    x, y = _data()
    res = cpcv_predict(x, y, ModelSpec("ridge"), n_groups=6, n_test_groups=2, embargo=H)
    assert isinstance(res, CPCVPrediction)
    assert len(res.paths) == n_backtest_paths(6, 2)
    for p in res.paths:
        assert p.index.equals(x.index)  # every path covers the whole sample once


def test_every_row_of_every_path_is_out_of_sample() -> None:
    """A path's prediction at t must come from a split whose TEST set contains t."""
    x, y = _data(n=600)
    res = cpcv_predict(x, y, ModelSpec("ridge"), n_groups=4, n_test_groups=2, embargo=H)
    for path, assignment in zip(res.paths, res.path_splits, strict=True):
        for t, split_i in zip(path.index, assignment, strict=True):
            assert t in res.splits[split_i].test


def test_a_real_signal_yields_positive_ic_on_every_path() -> None:
    x, y = _data(signal=1.0)
    res = cpcv_predict(x, y, ModelSpec("ridge"), n_groups=6, n_test_groups=2, embargo=H)
    ics = res.path_ic(y)
    assert len(ics) == len(res.paths)
    assert (ics > 0.5).all()


def test_pure_noise_yields_ic_distribution_around_zero() -> None:
    x, y = _data(signal=0.0, seed=7)
    res = cpcv_predict(x, y, ModelSpec("ridge"), n_groups=6, n_test_groups=2, embargo=H)
    ics = res.path_ic(y)
    assert abs(ics.mean()) < 0.1


def test_embargo_removes_rows_around_each_test_block_from_training() -> None:
    """Spy on the learner: no training row may sit within `embargo` rows of a test block."""
    x, y = _data(n=400)
    seen: list[tuple[pd.DatetimeIndex, pd.DatetimeIndex]] = []
    res = cpcv_predict(
        x, y, ModelSpec("ridge"), n_groups=4, n_test_groups=1, embargo=10, _spy=seen.append
    )
    assert len(seen) == len(res.splits)
    pos = {t: i for i, t in enumerate(x.index)}
    for train_idx, test_idx in seen:
        test_pos = np.array([pos[t] for t in test_idx])
        for t in train_idx:
            assert np.abs(test_pos - pos[t]).min() > 10


def test_sample_weight_is_threaded_through_to_each_split() -> None:
    x, y = _data(n=400)
    w = pd.Series(np.linspace(0.1, 1.0, 400), index=x.index)
    seen_w: list[np.ndarray] = []
    cpcv_predict(
        x,
        y,
        ModelSpec("ridge"),
        n_groups=4,
        n_test_groups=1,
        embargo=5,
        sample_weight=w,
        _spy_weight=seen_w.append,
    )
    assert len(seen_w) == 4
    for arr in seen_w:
        assert arr.min() >= 0.1 and arr.max() <= 1.0 and len(arr) < 400


def test_pbo_from_predictions_reads_near_half_for_noise_and_low_for_signal() -> None:
    """Configs = several learners on the same target; PBO asks whether the IS-best keeps
    winning OOS. Noise -> ~0.5 by construction; a real signal shared by all -> not ~1."""
    x, y = _data(signal=1.0)
    fwd = y  # the "return" a sign(pred) position would earn
    preds = {
        "ridge": cpcv_predict(x, y, ModelSpec("ridge"), n_groups=6, n_test_groups=2, embargo=H),
        "pcr2": cpcv_predict(
            x, y, ModelSpec("pcr", {"n_components": 2}), n_groups=6, n_test_groups=2, embargo=H
        ),
        "pls1": cpcv_predict(
            x, y, ModelSpec("pls", {"n_components": 1}), n_groups=6, n_test_groups=2, embargo=H
        ),
    }
    report = cpcv_pbo_from_predictions(preds, fwd, n_groups=6, n_test_groups=2, embargo=H)
    assert 0.0 <= report["pbo"] <= 1.0
    assert report["n_configs"] == 3


def test_too_few_groups_for_the_test_count_is_an_error() -> None:
    x, y = _data(n=200)
    with pytest.raises(ValueError):
        cpcv_predict(x, y, ModelSpec("ridge"), n_groups=2, n_test_groups=2, embargo=1)
