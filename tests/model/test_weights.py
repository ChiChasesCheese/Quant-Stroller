"""Seam 2 — ``quant.model.weights.uniqueness_weights``: de Prado's average uniqueness.

An h-day forward label at row t is "alive" over (t, t+h]; when rows are daily, ~h labels
overlap at any moment and an equal-weight fit counts each observation ~h times. The weight
of row i is the mean over its life of 1/concurrency — 1 when nothing overlaps, ~1/h when
everything does. Pure function of the index and the horizon.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.model.weights import uniqueness_weights


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.bdate_range("2020-01-01", periods=n, tz="UTC")


def test_non_overlapping_labels_have_weight_one() -> None:
    w = uniqueness_weights(_idx(50), horizon=1)
    assert w.index.equals(_idx(50))
    np.testing.assert_allclose(w.to_numpy(), 1.0)


def test_fully_overlapping_labels_weigh_about_one_over_h() -> None:
    n, h = 500, 21
    w = uniqueness_weights(_idx(n), horizon=h)
    interior = w.iloc[h:-h]
    assert interior.mean() == pytest.approx(1.0 / h, rel=0.05)
    assert (interior > 0).all()


def test_edges_are_less_crowded_and_so_weigh_more() -> None:
    """The first label overlaps only with those after it; the last only with those before."""
    w = uniqueness_weights(_idx(300), horizon=21)
    assert w.iloc[0] > w.iloc[150]
    assert w.iloc[-1] > w.iloc[150]


def test_weights_are_finite_positive_and_scale_free() -> None:
    w = uniqueness_weights(_idx(120), horizon=5)
    assert np.isfinite(w).all() and (w > 0).all()
    assert w.max() <= 1.0 + 1e-12


def test_subset_of_rows_recomputes_concurrency_over_those_rows_only() -> None:
    """Training on every 21st row (stride = h) must come back as weight 1 everywhere:
    the caller thinned the labels, so nothing overlaps any more."""
    idx = _idx(420)[::21]
    w = uniqueness_weights(idx, horizon=21)
    np.testing.assert_allclose(w.to_numpy(), 1.0)


def test_horizon_must_be_positive() -> None:
    with pytest.raises(ValueError):
        uniqueness_weights(_idx(10), horizon=0)
