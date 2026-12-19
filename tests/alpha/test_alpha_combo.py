"""Portfolio-combo primitives — inverse-vol (risk-parity) sleeve blending, hold extension,
and the correlation diagnosis. Synthetic data only, zero network. These tests are the spec:
the names state the behavior ("uncorrelated sleeves with vol 1:2 get inverse-vol weights", "a
value visible before the formation date is a violation"), so the smallcap low-risk combo can be
built causally and honestly."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.combo import (
    annual_turnover,
    combine_sleeves,
    extend_hold,
    inverse_vol_weights,
    sleeve_corr,
    sleeve_returns,
)


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")


def test_sleeve_returns_is_lagged_book_dot_return() -> None:
    # weight formed on t-1 earns the asset return on t: r(t) = sum(w(t-1) . ret(t)).
    idx = _idx(4)
    weights = pd.DataFrame({"A": [1.0, 1.0, 0.0, 0.0], "B": [0.0, 0.0, 1.0, 1.0]}, index=idx)
    rets = pd.DataFrame({"A": [0.0, 0.10, 0.10, 0.0], "B": [0.0, 0.0, 0.0, 0.20]}, index=idx)
    r = sleeve_returns(weights, rets)
    # day1: held A (w day0) * A ret day1 = 0.10 ; day3: held B * B ret day3 = 0.20
    assert abs(r.iloc[1] - 0.10) < 1e-12
    assert abs(r.iloc[3] - 0.20) < 1e-12


def test_sleeve_returns_does_not_peek_future() -> None:
    # truncating the tail must not change earlier realized sleeve returns (causality).
    idx = _idx(30)
    rng = np.random.default_rng(0)
    weights = pd.DataFrame(
        rng.integers(0, 2, size=(30, 3)).astype(float), index=idx, columns=list("ABC")
    )
    rets = pd.DataFrame(rng.normal(0, 0.02, size=(30, 3)), index=idx, columns=list("ABC"))
    full = sleeve_returns(weights, rets)
    trunc = sleeve_returns(weights.iloc[:-5], rets.iloc[:-5])
    pd.testing.assert_series_equal(full.iloc[:-5], trunc, check_freq=False)


def test_inverse_vol_gives_more_weight_to_the_calmer_sleeve() -> None:
    # two uncorrelated sleeves with a 1:2 vol ratio -> inverse-vol weight ratio ~2:1.
    n = 500
    idx = _idx(n)
    rng = np.random.default_rng(42)
    calm = pd.Series(rng.normal(0, 0.01, n), index=idx)  # vol 1x
    wild = pd.Series(rng.normal(0, 0.02, n), index=idx)  # vol 2x
    alpha = inverse_vol_weights({"calm": calm, "wild": wild}, vol_lookback=120)
    last = alpha.iloc[-1]
    assert abs(last.sum() - 1.0) < 1e-9  # weights normalize
    assert last["calm"] > last["wild"]
    assert 1.6 < last["calm"] / last["wild"] < 2.5  # ~2:1 inverse-vol


def test_inverse_vol_weights_are_causal() -> None:
    # alpha at date t must use only vol strictly before t: mutate a future return, earlier
    # alpha is unchanged.
    n = 300
    idx = _idx(n)
    rng = np.random.default_rng(7)
    a = pd.Series(rng.normal(0, 0.01, n), index=idx)
    b = pd.Series(rng.normal(0, 0.02, n), index=idx)
    base = inverse_vol_weights({"a": a, "b": b}, vol_lookback=60)
    a2 = a.copy()
    a2.iloc[-1] += 5.0  # explode the very last return
    mutated = inverse_vol_weights({"a": a2, "b": b}, vol_lookback=60)
    pd.testing.assert_frame_equal(base.iloc[:-1], mutated.iloc[:-1])


def test_combine_sleeves_is_the_alpha_weighted_sum() -> None:
    idx = _idx(3)
    w1 = pd.DataFrame({"X": [1.0, 1.0, 1.0], "Y": [0.0, 0.0, 0.0]}, index=idx)
    w2 = pd.DataFrame({"X": [0.0, 0.0, 0.0], "Y": [1.0, 1.0, 1.0]}, index=idx)
    alpha = pd.DataFrame({"s1": [0.25, 0.25, 0.25], "s2": [0.75, 0.75, 0.75]}, index=idx)
    combined = combine_sleeves({"s1": w1, "s2": w2}, alpha)
    assert abs(combined["X"].iloc[0] - 0.25) < 1e-12
    assert abs(combined["Y"].iloc[0] - 0.75) < 1e-12


# --- annual_turnover: the NaN contract -------------------------------------------------
# A (date x code) weight panel carries two different kinds of hole, and they bill differently:
#   * a NaN *cell* on a bar that has other data = the name is not in that day's PIT universe,
#     i.e. we hold NONE of it. Entering/leaving is a real trade we pay for.
#   * an all-NaN *bar* = the panel has no observation for that day at all. Reading it as "flat"
#     invents a liquidation and a re-entry that never happened.
# Both public entry points (``alpha.combo`` and ``experiment.capacity``) must agree — they are
# one implementation, and this is the semantics it implements.


def test_annual_turnover_excludes_the_first_bar_rather_than_scoring_it_zero() -> None:
    # A book that fully flips A<->B every bar turns over 1.0 one-way per bar, so the annualized
    # figure is exactly ``periods_per_year``. The first bar has no prior book to difference
    # against; scoring it as a 0-turnover bar (instead of excluding it) drags the mean by
    # (N-1)/N and silently under-reports the cost of any short panel.
    idx = _idx(4)
    w = pd.DataFrame(
        [[1.0, 0.0], [0.0, 1.0], [1.0, 0.0], [0.0, 1.0]], index=idx, columns=["A", "B"]
    )
    assert annual_turnover(w, periods_per_year=252) == pytest.approx(252.0, rel=1e-9)


def test_annual_turnover_charges_a_name_entering_from_outside_the_universe() -> None:
    # B is outside the universe (NaN) for two bars, then the book swaps entirely into it.
    # We really do buy 100% of B and sell 100% of A, so that bar costs 1.0 one-way. Treating
    # B's NaN->1.0 step as "no data, skip this cell" would model the purchase as free.
    idx = _idx(4)
    w = pd.DataFrame(
        [[1.0, np.nan], [1.0, np.nan], [0.0, 1.0], [0.0, 1.0]], index=idx, columns=["A", "B"]
    )
    # scored bars (bar 1 excluded): 0.0, then 0.5*(|0-1| + |1-0|) = 1.0, then 0.0 -> mean 1/3
    assert annual_turnover(w, periods_per_year=252) == pytest.approx(84.0, rel=1e-9)


def test_annual_turnover_treats_an_all_nan_bar_as_missing_data_not_a_liquidation() -> None:
    # The book holds A throughout and never trades; bar 2 is simply not observed. Filling that
    # bar with zeros manufactures a full sell-then-buy round trip out of a data hole.
    idx = _idx(4)
    w = pd.DataFrame(
        [[1.0, 0.0], [np.nan, np.nan], [1.0, 0.0], [1.0, 0.0]], index=idx, columns=["A", "B"]
    )
    assert annual_turnover(w, periods_per_year=252) == pytest.approx(0.0, abs=1e-12)


def test_extend_hold_cuts_rebalance_frequency_and_turnover() -> None:
    # a book that jumps every month; extending the hold to 3 months makes it jump quarterly,
    # so annualized turnover drops by ~3x.
    idx = pd.date_range("2020-01-01", periods=252, freq="B", tz="UTC")
    per = pd.PeriodIndex(idx, freq="M")
    # a fresh random long name each month -> full monthly churn
    rng = np.random.default_rng(1)
    cols = [f"c{i}" for i in range(12)]
    w = pd.DataFrame(0.0, index=idx, columns=cols)
    months = sorted(set(per))
    for m in months:
        pick = cols[rng.integers(0, len(cols))]
        w.loc[per == m, pick] = 1.0
    held = extend_hold(w, months=3)
    t_month = annual_turnover(w)
    t_quarter = annual_turnover(held)
    assert t_quarter < t_month * 0.6  # meaningfully lower turnover
    # the held book only changes on quarter starts
    changes = held.diff().abs().sum(axis=1)
    n_change_days = int((changes > 1e-9).sum())
    assert n_change_days <= 4  # ~4 quarters/year


def test_sleeve_corr_identical_is_one_independent_near_zero() -> None:
    n = 600
    idx = _idx(n)
    rng = np.random.default_rng(3)
    a = pd.Series(rng.normal(0, 0.01, n), index=idx)
    b = pd.Series(rng.normal(0, 0.01, n), index=idx)
    corr = sleeve_corr({"a": a, "a_copy": a.copy(), "b": b})
    assert abs(corr.loc["a", "a_copy"] - 1.0) < 1e-9
    assert abs(corr.loc["a", "b"]) < 0.2  # independent draws ~0
