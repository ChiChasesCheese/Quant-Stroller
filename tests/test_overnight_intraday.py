"""Overnight/intraday decomposition — sign, shape, causality, and math correctness.

Every anomaly we build on this decomposition assumes the two components partition the
close-to-close return exactly: ``(1 + overnight)(1 + intraday) == 1 + total``. The first
test pins that identity down. The rest cover empty-frame / NaN / lookahead behaviour.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.overnight_intraday import (
    intraday_returns,
    intraday_score,
    overnight_minus_intraday_score,
    overnight_returns,
    overnight_score,
)


def _panel(o: list[list[float]], c: list[list[float]]) -> tuple[pd.DataFrame, pd.DataFrame]:
    idx = pd.date_range("2024-01-01", periods=len(o), freq="D", tz="UTC")
    cols = ["A", "B"]
    return pd.DataFrame(o, index=idx, columns=cols), pd.DataFrame(c, index=idx, columns=cols)


def test_two_sessions_compose_to_the_close_to_close_return() -> None:
    # (1+overnight_t)(1+intraday_t) == close_t / close_{t-1}, the anomaly's foundation.
    open_, close = _panel(
        [[100.0, 50.0], [101.0, 49.0], [102.0, 48.5], [102.5, 49.5]],
        [[100.5, 49.8], [101.5, 48.8], [102.2, 49.0], [103.0, 50.0]],
    )
    on = overnight_returns(open_, close)
    id_ = intraday_returns(open_, close)
    total = close.pct_change(fill_method=None)
    compound = (1 + on) * (1 + id_) - 1
    pd.testing.assert_frame_equal(compound.iloc[1:], total.iloc[1:], check_names=False)


def test_return_shapes_and_dtypes_match_input() -> None:
    open_, close = _panel([[1.0, 2.0], [1.1, 2.1]], [[1.05, 2.05], [1.15, 2.15]])
    on = overnight_returns(open_, close)
    id_ = intraday_returns(open_, close)
    assert on.shape == open_.shape
    assert id_.shape == open_.shape
    assert on.dtypes.eq(np.float64).all()
    assert id_.dtypes.eq(np.float64).all()


def test_first_bar_overnight_is_nan_no_prior_close() -> None:
    open_, close = _panel([[1.0, 2.0], [1.1, 2.1]], [[1.05, 2.05], [1.15, 2.15]])
    on = overnight_returns(open_, close)
    assert on.iloc[0].isna().all()  # no close_{t-1} available
    assert not on.iloc[1].isna().any()


def test_empty_frame_returns_empty_frame() -> None:
    empty = pd.DataFrame()
    assert overnight_returns(empty, empty).empty
    assert intraday_returns(empty, empty).empty
    assert overnight_score(empty, empty, lookback=5).empty
    assert intraday_score(empty, empty, lookback=5).empty


def test_score_matches_rolling_mean_by_hand() -> None:
    open_, close = _panel(
        [[100.0, 200.0], [101.0, 201.0], [102.0, 202.0], [103.0, 203.0], [104.0, 204.0]],
        [[100.5, 200.5], [101.5, 201.5], [102.5, 202.5], [103.5, 203.5], [104.5, 204.5]],
    )
    on = overnight_returns(open_, close)
    id_ = intraday_returns(open_, close)
    pd.testing.assert_frame_equal(
        overnight_score(open_, close, lookback=2),
        on.rolling(2, min_periods=2).mean(),
        check_names=False,
    )
    pd.testing.assert_frame_equal(
        intraday_score(open_, close, lookback=2),
        -id_.rolling(2, min_periods=2).mean(),
        check_names=False,
    )
    pd.testing.assert_frame_equal(
        overnight_minus_intraday_score(open_, close, lookback=2),
        overnight_score(open_, close, lookback=2) + intraday_score(open_, close, lookback=2),
        check_names=False,
    )


def test_intraday_score_higher_for_names_that_recently_sold_off_intraday() -> None:
    # By construction A opens flat then drops through the day (negative intraday);
    # B opens flat then rallies (positive intraday). Reversal predicts A > B tomorrow,
    # so intraday_score(A) > intraday_score(B).
    open_, close = _panel(
        [[100.0, 100.0], [100.0, 100.0], [100.0, 100.0], [100.0, 100.0]],
        [[99.0, 101.0], [99.0, 101.0], [99.0, 101.0], [99.0, 101.0]],
    )
    sc = intraday_score(open_, close, lookback=2)
    assert (sc["A"].dropna() > sc["B"].dropna()).all()


def test_overnight_score_higher_for_names_with_persistent_positive_gaps() -> None:
    open_, close = _panel(
        [[100.0, 100.0], [102.0, 99.0], [104.0, 98.0], [106.0, 97.0]],
        [[100.0, 100.0], [102.0, 99.0], [104.0, 98.0], [106.0, 97.0]],
    )
    sc = overnight_score(open_, close, lookback=2)
    assert (sc["A"].dropna() > sc["B"].dropna()).all()


def test_nans_propagate_and_do_not_break_downstream_reindex() -> None:
    open_, close = _panel(
        [[np.nan, 2.0], [1.1, 2.1], [1.2, np.nan]], [[1.0, 2.0], [1.1, 2.1], [1.2, 2.2]]
    )
    on = overnight_returns(open_, close)
    id_ = intraday_returns(open_, close)
    # Missing open makes both sessions NaN for that cell; other cells stay finite.
    assert np.isnan(on.iloc[2, 1])  # B row 2 open is NaN
    assert np.isnan(id_.iloc[0, 0])  # A row 0 open is NaN
    assert np.isnan(id_.iloc[2, 1])  # B row 2 open is NaN
    assert np.isfinite(on.iloc[1, 0])  # A row 1 open present, prior close present
    assert np.isfinite(id_.iloc[1, 0])  # A row 1 both present


def test_truncation_invariance_no_lookahead() -> None:
    """Values up to t must not change when future rows are removed — this is the property
    the harness's truncation-invariance gate checks; here we sanity-check it directly."""
    idx = pd.date_range("2024-01-01", periods=30, freq="D", tz="UTC")
    rng = np.random.default_rng(0)
    close = pd.DataFrame(100 * (1 + rng.normal(0, 0.01, (30, 3))).cumprod(axis=0), index=idx)
    open_ = close.shift(1).fillna(close.iloc[0]) * (1 + 0.001 * rng.normal(0, 1, (30, 3)))
    open_.index = idx
    full = overnight_minus_intraday_score(open_, close, lookback=5)
    trunc = overnight_minus_intraday_score(open_.iloc[:20], close.iloc[:20], lookback=5)
    pd.testing.assert_frame_equal(full.iloc[:20], trunc, check_names=False)


def test_lookback_must_be_positive() -> None:
    open_, close = _panel([[1.0, 2.0], [1.1, 2.1]], [[1.05, 2.05], [1.15, 2.15]])
    with pytest.raises(ValueError):
        overnight_score(open_, close, lookback=0)
    with pytest.raises(ValueError):
        intraday_score(open_, close, lookback=0)
    with pytest.raises(ValueError):
        overnight_minus_intraday_score(open_, close, lookback=-1)


def test_alignment_when_open_and_close_differ_in_columns() -> None:
    # Open panel misses B, close panel has both A and B — the return uses union columns
    # and returns NaN where inputs are missing, so downstream ranking is well-defined.
    idx = pd.date_range("2024-01-01", periods=3, freq="D", tz="UTC")
    open_ = pd.DataFrame({"A": [1.0, 1.1, 1.2]}, index=idx)
    close = pd.DataFrame({"A": [1.05, 1.15, 1.25], "B": [2.0, 2.1, 2.2]}, index=idx)
    on = overnight_returns(open_, close)
    assert set(on.columns) == {"A", "B"}
    assert on["B"].isna().all()
