"""Spec for turning macroflow OOS predictions into a gate-ready timing signal."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.macroflow.signals import timing_weights


def _preds(values: list[float], start: str = "2020-01-01") -> pd.Series:
    idx = pd.bdate_range(start, periods=len(values), tz="UTC")
    return pd.Series(values, index=idx)


def test_long_when_prediction_positive_flat_otherwise() -> None:
    w = timing_weights(_preds([0.01, -0.01, 0.0, 0.02]), asset="SPX")
    assert list(w.columns) == ["SPX"]
    assert w["SPX"].tolist() == [1.0, 0.0, 0.0, 1.0]


def test_missing_predictions_are_flat_not_forward_filled() -> None:
    """A day the model never scored is a day with no position — never the last known bet."""
    p = _preds([0.01, np.nan, 0.02])
    w = timing_weights(p, asset="SPX")
    assert w["SPX"].tolist() == [1.0, 0.0, 1.0]


def test_reindexes_onto_the_trading_grid_without_inventing_days() -> None:
    p = _preds([0.01, 0.02], start="2020-01-06")
    grid = pd.bdate_range("2020-01-02", periods=6, tz="UTC")
    w = timing_weights(p, asset="SPX", index=grid)
    assert w.index.equals(grid)
    assert w["SPX"].tolist() == [0.0, 0.0, 1.0, 1.0, 0.0, 0.0]


def test_long_short_mode_is_plus_or_minus_one() -> None:
    w = timing_weights(_preds([0.01, -0.01, 0.0]), asset="BTC", mode="long_short")
    assert w["BTC"].tolist() == [1.0, -1.0, 0.0]


def test_unknown_mode_rejected() -> None:
    with pytest.raises(ValueError):
        timing_weights(_preds([0.01]), asset="SPX", mode="martingale")


def test_weights_never_use_a_future_prediction() -> None:
    """Editing the prediction at T must not change any weight before T."""
    p = _preds([0.01, -0.02, 0.03, -0.04, 0.05])
    base = timing_weights(p, asset="SPX")
    bumped = p.copy()
    bumped.iloc[3] = 1.0
    after = timing_weights(bumped, asset="SPX")
    pd.testing.assert_frame_equal(base.iloc[:3], after.iloc[:3])
