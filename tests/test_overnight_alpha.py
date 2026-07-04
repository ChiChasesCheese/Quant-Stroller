"""Overnight/intraday decomposition — pure math + causality + shape/dtype/NaN contract."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.overnight import (
    intraday_returns,
    overnight_minus_intraday_score,
    overnight_returns,
    overnight_score,
)


def _panel(
    open_vals: list[list[float]], close_vals: list[list[float]]
) -> tuple[pd.DataFrame, pd.DataFrame]:
    idx = pd.date_range("2024-01-01", periods=len(open_vals), freq="B", tz="UTC")
    o = pd.DataFrame(open_vals, index=idx, columns=["A", "B"])
    c = pd.DataFrame(close_vals, index=idx, columns=["A", "B"])
    return o, c


def test_overnight_return_definition() -> None:
    # open_t / close_{t-1} - 1: first row is NaN (no previous close).
    o, c = _panel(
        open_vals=[[100.0, 200.0], [102.0, 199.0], [101.0, 205.0]],
        close_vals=[[101.0, 198.0], [100.0, 202.0], [103.0, 203.0]],
    )
    on = overnight_returns(o, c)
    assert np.isnan(on.iloc[0]).all()
    # 102 / 101 - 1 ≈ 0.00990099
    assert on.iloc[1]["A"] == pytest.approx(102.0 / 101.0 - 1.0)
    # 199 / 198 - 1 ≈ 0.00505051
    assert on.iloc[1]["B"] == pytest.approx(199.0 / 198.0 - 1.0)
    # 101 / 100 - 1 = 0.01
    assert on.iloc[2]["A"] == pytest.approx(0.01)
    # 205 / 202 - 1 ≈ 0.01485
    assert on.iloc[2]["B"] == pytest.approx(205.0 / 202.0 - 1.0)


def test_intraday_return_definition() -> None:
    # close_t / open_t - 1: no NaN at row 0 (both fields present).
    o, c = _panel(
        open_vals=[[100.0, 200.0], [102.0, 199.0]],
        close_vals=[[101.0, 198.0], [100.0, 202.0]],
    )
    day = intraday_returns(o, c)
    # 101/100 - 1 = 0.01
    assert day.iloc[0]["A"] == pytest.approx(0.01)
    # 198/200 - 1 = -0.01
    assert day.iloc[0]["B"] == pytest.approx(-0.01)
    # 100/102 - 1 ≈ -0.01961
    assert day.iloc[1]["A"] == pytest.approx(100.0 / 102.0 - 1.0)
    # 202/199 - 1 ≈ 0.01508
    assert day.iloc[1]["B"] == pytest.approx(202.0 / 199.0 - 1.0)


def test_total_return_reconciles_to_close_pct_change() -> None:
    # (1 + on) * (1 + id) - 1 == close.pct_change() where both legs are defined.
    rng = np.random.default_rng(0)
    n = 60
    idx = pd.date_range("2024-01-01", periods=n, freq="B", tz="UTC")
    c = pd.DataFrame(
        100 * np.exp(rng.normal(0, 0.01, (n, 3)).cumsum(axis=0)), index=idx, columns=list("ABC")
    )
    # opens: half-way between prior close and current close plus a small jitter.
    o = pd.DataFrame(
        0.5 * (c.shift(1).to_numpy() + c.to_numpy()) * (1 + 0.001 * rng.normal(size=(n, 3))),
        index=idx,
        columns=list("ABC"),
    )
    on = overnight_returns(o, c)
    day = intraday_returns(o, c)
    total = (1 + on) * (1 + day) - 1
    ref = c.pct_change(fill_method=None)
    joint = total.notna() & ref.notna()
    diff = (total - ref).abs().where(joint)
    # numerically identical to close.pct_change() within float noise.
    assert float(np.nanmax(diff.to_numpy())) < 1e-12


def test_overnight_score_shape_and_min_periods() -> None:
    o, c = _panel(
        open_vals=[[100.0, 200.0]] * 8,
        close_vals=[[100.0, 200.0]] * 8,
    )
    s = overnight_score(o, c, lookback=3)
    # No lookahead: first `lookback` rows undefined (min_periods=lookback), then defined.
    assert s.iloc[:3].isna().all().all()
    assert s.iloc[3:].notna().all().all()
    assert s.shape == (8, 2)
    assert list(s.columns) == ["A", "B"]


def test_score_rejects_bad_lookback() -> None:
    o, c = _panel([[100.0, 100.0]], [[100.0, 100.0]])
    with pytest.raises(ValueError):
        overnight_score(o, c, lookback=0)
    with pytest.raises(ValueError):
        overnight_minus_intraday_score(o, c, lookback=-1)


def test_shape_mismatch_raises() -> None:
    idx1 = pd.date_range("2024-01-01", periods=3, freq="B", tz="UTC")
    idx2 = pd.date_range("2024-02-01", periods=3, freq="B", tz="UTC")
    o = pd.DataFrame(np.zeros((3, 2)), index=idx1, columns=["A", "B"])
    c = pd.DataFrame(np.zeros((3, 2)), index=idx2, columns=["A", "B"])
    with pytest.raises(ValueError):
        overnight_returns(o, c)
    o2 = pd.DataFrame(np.zeros((3, 2)), index=idx1, columns=["A", "B"])
    c2 = pd.DataFrame(np.zeros((3, 2)), index=idx1, columns=["A", "C"])
    with pytest.raises(ValueError):
        overnight_returns(o2, c2)


def test_nan_input_propagates_not_silent() -> None:
    # A NaN in either leg for a given day yields NaN for that day's rolling sum.
    o, c = _panel(
        open_vals=[[100.0, 200.0]] * 6,
        close_vals=[[100.0, 200.0]] * 6,
    )
    # inject a NaN close in the middle -> both the current intraday and the NEXT overnight fail
    c.iloc[2, 0] = np.nan
    on = overnight_returns(o, c)
    # row 3 needs close_{t-1}, which is NaN -> NaN
    assert np.isnan(on.iloc[3, 0])
    # other column unaffected
    assert on.iloc[3, 1] == pytest.approx(0.0)


def test_truncation_invariance_on_shared_dates() -> None:
    # Recomputing the score on a future-truncated panel must give byte-identical
    # values on shared dates — the harness's truncation gate is what enforces this
    # for the strategy at large; the underlying primitive must respect it too.
    rng = np.random.default_rng(1)
    n = 80
    idx = pd.date_range("2024-01-01", periods=n, freq="B", tz="UTC")
    c = pd.DataFrame(
        100 * np.exp(rng.normal(0, 0.008, (n, 4)).cumsum(axis=0)), index=idx, columns=list("ABCD")
    )
    o = pd.DataFrame(
        c.shift(1).to_numpy() * (1 + 0.002 * rng.normal(size=(n, 4))),
        index=idx,
        columns=list("ABCD"),
    )
    full = overnight_minus_intraday_score(o, c, lookback=10)
    trunc = overnight_minus_intraday_score(o.iloc[:-15], c.iloc[:-15], lookback=10)
    shared = trunc.index
    diff = (full.loc[shared] - trunc).abs()
    assert float(np.nanmax(diff.to_numpy())) < 1e-12
