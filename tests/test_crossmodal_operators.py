"""Stair-step (slow-panel) operators (qs-sr6).

Fundamentals update quarterly and forward-fill to a daily grid, so a naive ``Std(pe, 6)`` sees
a constant and computes noise. ``days_since_change`` (staleness) and ``on_update`` (isolate the
change events) make a formula staleness-aware. These tests pin the values on a hand-built
stair panel, the causality (truncation-invariance), and that both are usable from the DSL.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha import operators as ops
from quant.alpha.jungle.dsl import evaluate


def _stair() -> pd.DataFrame:
    # one column that changes at rows 0, 3, 7 (quarterly-style steps)
    idx = pd.date_range("2020-01-01", periods=9, freq="B", tz="UTC")
    vals = [10, 10, 10, 20, 20, 20, 20, 35, 35]
    return pd.DataFrame({"A": vals}, index=idx, dtype=float)


def test_days_since_change_counts_bars_since_last_step() -> None:
    got = ops.days_since_change(_stair())["A"].tolist()
    assert got == [0, 1, 2, 0, 1, 2, 3, 0, 1]


def test_days_since_change_is_causal_truncation_invariant() -> None:
    x = _stair()
    full = ops.days_since_change(x)
    cut = 6
    partial = ops.days_since_change(x.iloc[:cut])
    pd.testing.assert_frame_equal(full.iloc[:cut], partial)


def test_days_since_change_leaves_leading_nan() -> None:
    idx = pd.date_range("2020-01-01", periods=4, freq="B", tz="UTC")
    x = pd.DataFrame({"A": [np.nan, np.nan, 5.0, 5.0]}, index=idx)
    got = ops.days_since_change(x)["A"].tolist()
    assert np.isnan(got[0]) and np.isnan(got[1])  # no value yet -> staleness undefined
    assert got[2] == 0 and got[3] == 1


def test_on_update_keeps_only_change_bars() -> None:
    out = ops.on_update(_stair())["A"]
    # non-NaN exactly on the step bars (0, 3, 7), carrying the new value
    assert out.notna().tolist() == [True, False, False, True, False, False, False, True, False]
    assert out.dropna().tolist() == [10.0, 20.0, 35.0]


def test_operators_are_callable_from_the_dsl() -> None:
    x = _stair()
    bundle = {
        "open": x,
        "high": x,
        "low": x,
        "close": x,
        "volume": x,
        "pe": x,  # a slow cross-modal field (allowed by the bundle-keyed allowlist, qs-sr1)
    }
    ds = evaluate("DaysSince(pe)", bundle)
    pd.testing.assert_frame_equal(ds, ops.days_since_change(x))
    ou = evaluate("OnUpdate(pe)", bundle)
    pd.testing.assert_frame_equal(ou, ops.on_update(x))
