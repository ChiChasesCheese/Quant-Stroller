"""TDD spec for the overnight-intraday tug-of-war factors and the L/S weight builder.

Test names are the behaviour spec — each one names one *observable* the module must
satisfy. The panels are tiny synthetic constructions where the arithmetic answer is
obvious by inspection, so a green test is unambiguous evidence of the observable.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.overnight_intraday import (
    intraday_returns,
    overnight_returns,
    trailing_session_score,
    tug_of_war_score,
)
from quant.alpha.overnight_intraday_ls import tug_of_war_ls_weights


def _panels(
    open_series: dict[str, list[float]], close_series: dict[str, list[float]]
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (open_panel, close_panel). Positional order matches ``overnight_returns``."""
    n = len(next(iter(open_series.values())))
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return (
        pd.DataFrame(open_series, index=idx),
        pd.DataFrame(close_series, index=idx),
    )


def test_overnight_matches_open_over_prior_close() -> None:
    # open=110 today, close=100 yesterday  ->  10% overnight gap
    open_, close = _panels(
        {"AAA": [100.0, 110.0, 100.0]},
        {"AAA": [100.0, 100.0, 105.0]},
    )
    on = overnight_returns(open_, close)
    assert np.isnan(on.iloc[0, 0])  # first row has no prior close
    assert abs(on.iloc[1, 0] - 0.10) < 1e-12  # (110 - 100) / 100
    assert abs(on.iloc[2, 0] - (100.0 / 100.0 - 1.0)) < 1e-12


def test_intraday_matches_close_over_open() -> None:
    open_, close = _panels(
        {"AAA": [100.0, 100.0]},
        {"AAA": [95.0, 108.0]},
    )
    id_ = intraday_returns(open_, close)
    assert abs(id_.iloc[0, 0] - (-0.05)) < 1e-12
    assert abs(id_.iloc[1, 0] - 0.08) < 1e-12


def test_overnight_and_intraday_compose_to_total_return() -> None:
    open_, close = _panels(
        {"AAA": [100.0, 100.0, 100.0, 100.0]},
        {"AAA": [100.0, 108.0, 96.0, 105.0]},
    )
    on = overnight_returns(open_, close)
    id_ = intraday_returns(open_, close)
    total = close.pct_change(fill_method=None)
    composed = (1 + on) * (1 + id_) - 1
    # (1 + overnight) * (1 + intraday) - 1 == close/close_prior - 1 == pct_change
    for i in [1, 2, 3]:
        assert abs(composed.iloc[i, 0] - total.iloc[i, 0]) < 1e-12


def test_overnight_returns_a_bad_zero_prior_close_becomes_nan_not_inf() -> None:
    open_, close = _panels(
        {"AAA": [10.0, 20.0]},
        {"AAA": [0.0, 15.0]},  # zero prior close on row 0 makes shift(1)[1] = 0 -> inf
    )
    on = overnight_returns(open_, close)
    assert np.isnan(on.iloc[1, 0])


def test_trailing_score_needs_full_window_before_it_emits() -> None:
    open_, close = _panels(
        {"AAA": [100.0] * 5},
        {"AAA": [100.0, 101.0, 102.0, 103.0, 104.0]},
    )
    on = overnight_returns(open_, close)
    s = trailing_session_score(on, lookback=3)
    # rows 0..2 have <3 samples of the shifted overnight (first is NaN by construction)
    assert s.iloc[:3, 0].isna().all()
    # from row 3 on there are 3 non-NaN overnight values
    assert not np.isnan(s.iloc[3, 0])


def test_trailing_score_rejects_lookback_below_one() -> None:
    open_, close = _panels({"AAA": [1.0, 2.0]}, {"AAA": [1.0, 2.0]})
    on = overnight_returns(open_, close)
    try:
        trailing_session_score(on, lookback=0)
    except ValueError:
        return
    raise AssertionError("expected ValueError for lookback=0")


def test_tug_of_war_score_puts_long_side_on_persistent_overnight_stock() -> None:
    # Two names. AAA always rallies overnight and drifts down intraday (LPS style).
    # BBB does the opposite.  Combined score of AAA should exceed BBB's.
    n = 120
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    aaa_close = 100 * np.cumprod(1 + np.array([0.0] + [-0.002] * (n - 1)))
    aaa_open = np.r_[aaa_close[0], aaa_close[:-1] * 1.005]  # +0.5% overnight
    bbb_close = 100 * np.cumprod(1 + np.array([0.0] + [+0.002] * (n - 1)))
    bbb_open = np.r_[bbb_close[0], bbb_close[:-1] * 0.995]  # -0.5% overnight
    open_ = pd.DataFrame({"AAA": aaa_open, "BBB": bbb_open}, index=idx)
    close = pd.DataFrame({"AAA": aaa_close, "BBB": bbb_close}, index=idx)
    score = tug_of_war_score(open_, close, lookback=21)
    last = score.iloc[-1]
    assert last["AAA"] > last["BBB"]


def test_ls_weights_are_dollar_neutral_and_have_expected_gross() -> None:
    n = 90
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    rng = np.random.default_rng(0)
    open_ = pd.DataFrame(100 + rng.standard_normal((n, 10)).cumsum(axis=0), index=idx)
    close = open_ * (1 + rng.standard_normal((n, 10)) * 0.005)
    open_.columns = [f"S{i}" for i in range(10)]
    close.columns = [f"S{i}" for i in range(10)]
    bundle = {"open": open_, "close": close}
    w = tug_of_war_ls_weights(bundle, lookback=21, frac=0.2)
    # Look at a row past the first month rebalance
    row = w.iloc[-1]
    assert abs(row.sum()) < 1e-9  # dollar neutral
    assert abs(row.abs().sum() - 2.0) < 1e-9  # gross = 2


def test_ls_weights_are_causal_no_lookahead() -> None:
    """Truncating the input to date T must not change any weight at date <= T."""
    n = 90
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    rng = np.random.default_rng(1)
    open_ = pd.DataFrame(
        100 + rng.standard_normal((n, 8)).cumsum(axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(8)],
    )
    close = open_ * (1 + rng.standard_normal((n, 8)) * 0.005)
    close.columns = open_.columns
    full = tug_of_war_ls_weights({"open": open_, "close": close}, lookback=21, frac=0.25)
    cutoff = idx[60]
    truncated = tug_of_war_ls_weights(
        {"open": open_.loc[:cutoff], "close": close.loc[:cutoff]},
        lookback=21,
        frac=0.25,
    )
    common = full.loc[:cutoff]
    aligned = truncated.reindex_like(common).fillna(0.0)
    pd.testing.assert_frame_equal(common, aligned, check_dtype=False)


def test_ls_weights_gracefully_handle_all_nan_score_row() -> None:
    n = 5  # not enough history to build any score
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    open_ = pd.DataFrame(np.full((n, 5), 100.0), index=idx, columns=list("ABCDE"))
    close = pd.DataFrame(np.full((n, 5), 100.0), index=idx, columns=list("ABCDE"))
    w = tug_of_war_ls_weights({"open": open_, "close": close}, lookback=21, frac=0.2)
    assert (w == 0.0).all().all()
