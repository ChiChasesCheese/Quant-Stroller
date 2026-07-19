"""Formulaic-alpha operators: pin each primitive's semantics + causality (truncation invariance)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha import operators as op

_IDX = pd.date_range("2024-01-01", periods=5, freq="D", tz="UTC")
_A = pd.Series([3.0, 1.0, 2.0, 5.0, 4.0], index=_IDX)
_B = pd.Series([10.0, 20.0, 30.0, 40.0, 50.0], index=_IDX)


def _panel() -> pd.DataFrame:
    return pd.DataFrame({"A": _A, "B": _B})


def test_rank_is_cross_sectional_pct() -> None:
    r = op.rank(_panel())
    assert r["A"].iloc[0] == pytest.approx(0.5)  # A=3 < B=10 -> lower rank
    assert r["B"].iloc[0] == pytest.approx(1.0)


def test_delta_and_delay() -> None:
    assert op.delta(_panel(), 1)["A"].tolist()[1:] == [-2.0, 1.0, 3.0, -1.0]
    assert op.delay(_panel(), 1)["A"].tolist()[1:] == [3.0, 1.0, 2.0, 5.0]


def test_ts_rank_of_current_within_window() -> None:
    tr = op.ts_rank(_panel(), 3)["A"]
    assert np.isnan(tr.iloc[1])  # window not full yet
    assert tr.iloc[2] == pytest.approx(2 / 3)  # window [3,1,2], rank of 2
    assert tr.iloc[3] == pytest.approx(1.0)  # window [1,2,5], 5 is largest
    assert tr.iloc[4] == pytest.approx(2 / 3)  # window [2,5,4], rank of 4


def test_ts_argmax_position_in_window() -> None:
    am = op.ts_argmax(_panel(), 3)["A"]
    assert am.iloc[2] == 0.0  # [3,1,2] -> max at oldest
    assert am.iloc[3] == 2.0  # [1,2,5] -> max at newest
    assert am.iloc[4] == 1.0  # [2,5,4] -> max in middle


def test_decay_linear_weights_recent_heaviest() -> None:
    dl = op.decay_linear(_panel(), 3)["B"]
    assert dl.iloc[2] == pytest.approx((10 * 1 + 20 * 2 + 30 * 3) / 6)  # 23.33
    assert dl.iloc[3] == pytest.approx((20 * 1 + 30 * 2 + 40 * 3) / 6)  # 33.33


def test_scale_l1_normalizes_each_row() -> None:
    s = op.scale(_panel())
    assert s.abs().sum(axis=1).round(6).eq(1.0).all()


def test_signedpower_keeps_sign() -> None:
    x = pd.DataFrame({"A": [-2.0, 3.0]})
    sp = op.signedpower(x, 2.0)
    assert sp["A"].tolist() == [-4.0, 9.0]


def test_correlation_aligns_matching_columns() -> None:
    # correlation(open, close, d) correlates the SAME ticker's two series -> panels share columns
    x = pd.DataFrame({"A": _A}, index=_IDX)
    y = pd.DataFrame({"A": _B}, index=_IDX)
    c = op.correlation(x, y, 3)["A"]
    assert not np.isnan(c.iloc[2])  # defined once the window fills
    assert c.abs().iloc[2] <= 1.0 + 1e-9


@pytest.mark.parametrize(
    "fn", [lambda p: op.ts_rank(p, 3), lambda p: op.decay_linear(p, 3), lambda p: op.delta(p, 2)]
)
def test_operators_are_causal(fn) -> None:  # type: ignore[no-untyped-def]
    """Truncation invariance: value at t is unchanged when data after t is deleted."""
    full = fn(_panel())
    trunc = fn(_panel().iloc[:3])
    pd.testing.assert_frame_equal(full.iloc[:3], trunc, check_freq=False)


# ---- primitives promoted from quant.alpha.jungle.dsl (2026-07-15) -------------------
# operators.py calls itself "the shared substrate under both public factor zoos"; these four
# lived inside the jungle DSL, which made the substrate incomplete and jungle their only home.


def _mk(rows) -> pd.DataFrame:
    idx = pd.date_range("2021-01-01", periods=len(rows), freq="B", tz="UTC")
    return pd.DataFrame(rows, index=idx, columns=[f"S{i}" for i in range(len(rows[0]))])


def test_pct_is_percent_change_over_the_window() -> None:
    x = _mk([[10.0, 20.0], [11.0, 18.0], [12.1, 27.0]])
    out = op.pct(x, 2)
    assert out.iloc[2, 0] == pytest.approx(0.21)  # 12.1/10 - 1
    assert out.iloc[2, 1] == pytest.approx(0.35)  # 27/20 - 1
    assert out.iloc[:2].isna().all().all()


def test_pct_is_the_multiplicative_twin_of_delta() -> None:
    """delta(x,d) = x - x.shift(d); pct is the same idea in return space."""
    x = _mk([[10.0, 20.0], [11.0, 18.0], [12.1, 27.0]])
    assert (op.pct(x, 1) - op.delta(x, 1) / x.shift(1)).abs().max().max() < 1e-12


def test_skew_matches_pandas_rolling_skew() -> None:
    rng = np.random.default_rng(0)
    x = _mk(rng.normal(0, 1, (30, 3)).tolist())
    pd.testing.assert_frame_equal(op.skew(x, 10), x.rolling(10).skew())


def test_kurt_matches_pandas_rolling_kurt() -> None:
    rng = np.random.default_rng(1)
    x = _mk(rng.normal(0, 1, (30, 3)).tolist())
    pd.testing.assert_frame_equal(op.kurt(x, 10), x.rolling(10).kurt())


def test_ts_zscore_is_rolling_and_causal() -> None:
    """TIME-SERIES z-score — a different animal from features.cs_zscore (cross-sectional).
    Causality: truncating the future must not change the past."""
    rng = np.random.default_rng(2)
    x = _mk(rng.normal(0, 1, (40, 3)).tolist())
    z = op.ts_zscore(x, 10)
    expected = (x - x.rolling(10).mean()) / x.rolling(10).std().replace(0.0, np.nan)
    pd.testing.assert_frame_equal(z, expected)
    pd.testing.assert_frame_equal(op.ts_zscore(x.iloc[:25], 10), z.iloc[:25], check_freq=False)


def test_jungle_dsl_delegates_the_promoted_primitives() -> None:
    """The DSL's OPERATORS dict must be a vocabulary map (paper name -> substrate function),
    not a second home for the maths."""
    from quant.alpha.jungle.dsl import OPERATORS

    rng = np.random.default_rng(3)
    x = _mk(rng.normal(0, 1, (30, 3)).tolist())
    pd.testing.assert_frame_equal(OPERATORS["Pct"](x, 5), op.pct(x, 5))
    pd.testing.assert_frame_equal(OPERATORS["Skew"](x, 10), op.skew(x, 10))
    pd.testing.assert_frame_equal(OPERATORS["Kurt"](x, 10), op.kurt(x, 10))
    pd.testing.assert_frame_equal(OPERATORS["Zscore"](x, 10), op.ts_zscore(x, 10))
