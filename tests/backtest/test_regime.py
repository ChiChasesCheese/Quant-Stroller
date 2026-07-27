from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.regime import (
    DEFAULT_REGIMES,
    regime_breakdown,
    worst_regime,
)

# qs-qqk added ``status``: an all-NaN row used to conflate "the scorer never graded this
# window" with "this window isn't in the data", and only the first of those is a methodology
# bug you must fix before believing the run.
_COLS = ["start", "end", "n_days", "total_return", "sharpe", "max_drawdown", "status"]


def _series(start: str, end: str, *, tz: str | None = "UTC", seed: int = 0) -> pd.Series:
    idx = pd.date_range(start, end, freq="B", tz=tz)
    rng = np.random.default_rng(seed)
    return pd.Series(rng.normal(0.0005, 0.01, len(idx)), index=idx)


def test_breakdown_has_a_row_per_regime_plus_full() -> None:
    bd = regime_breakdown(_series("2007-01-01", "2023-12-31"))
    assert list(bd.index) == ["gfc_2008", "covid_2020", "hike_2022", "full"]
    assert list(bd.columns) == _COLS


def test_n_days_and_total_return_are_hand_checkable() -> None:
    returns = _series("2007-01-01", "2023-12-31")
    bd = regime_breakdown(returns)

    # The COVID window: slice independently and check n_days + compounded return.
    covid = returns.loc["2020-02-01":"2020-04-30"]
    assert bd.loc["covid_2020", "n_days"] == len(covid)
    expected_tr = float((1.0 + covid).prod() - 1.0)
    assert bd.loc["covid_2020", "total_return"] == pytest.approx(expected_tr)


def test_full_row_matches_whole_series() -> None:
    returns = _series("2007-01-01", "2023-12-31")
    bd = regime_breakdown(returns)

    assert bd.loc["full", "n_days"] == len(returns)
    expected_tr = float((1.0 + returns).prod() - 1.0)
    assert bd.loc["full", "total_return"] == pytest.approx(expected_tr)
    # Sharpe computed the canonical way (mean / std * sqrt(252)).
    expected_sharpe = float(returns.mean() / returns.std() * np.sqrt(252))
    assert bd.loc["full", "sharpe"] == pytest.approx(expected_sharpe)
    # start / end are the realized endpoints of the series.
    assert bd.loc["full", "start"] == returns.index[0]
    assert bd.loc["full", "end"] == returns.index[-1]


def test_window_outside_data_range_is_nan_not_crash() -> None:
    # Data only covers 2015 -> every named regime window misses it entirely.
    returns = pd.Series(0.001, index=pd.date_range("2015-01-01", "2016-01-01", freq="B", tz="UTC"))
    bd = regime_breakdown(returns)

    for name in ["gfc_2008", "covid_2020", "hike_2022"]:
        assert bd.loc[name, "n_days"] == 0
        assert pd.isna(bd.loc[name, "total_return"])
        assert pd.isna(bd.loc[name, "sharpe"])
        assert pd.isna(bd.loc[name, "max_drawdown"])
        assert pd.isna(bd.loc[name, "start"])
        assert pd.isna(bd.loc[name, "end"])
    # The full row is still computed.
    assert bd.loc["full", "n_days"] == len(returns)
    assert not pd.isna(bd.loc["full", "total_return"])


def test_tz_aware_and_naive_indices_agree() -> None:
    idx = pd.date_range("2007-06-01", "2009-06-01", freq="B")
    vals = np.random.default_rng(1).normal(0.0, 0.01, len(idx))
    naive = pd.Series(vals, index=idx)
    aware = pd.Series(vals, index=idx.tz_localize("UTC"))

    bd_naive = regime_breakdown(naive)
    bd_aware = regime_breakdown(aware)

    assert bd_naive.loc["gfc_2008", "n_days"] == bd_aware.loc["gfc_2008", "n_days"]
    assert bd_naive.loc["gfc_2008", "total_return"] == pytest.approx(
        bd_aware.loc["gfc_2008", "total_return"]
    )
    assert bd_naive.loc["gfc_2008", "sharpe"] == pytest.approx(bd_aware.loc["gfc_2008", "sharpe"])


def test_custom_regimes_are_respected() -> None:
    returns = _series("2010-01-01", "2012-12-31")
    custom = {"y2011": ("2011-01-01", "2011-12-31")}
    bd = regime_breakdown(returns, regimes=custom)
    assert list(bd.index) == ["y2011", "full"]
    y2011 = returns.loc["2011-01-01":"2011-12-31"]
    assert bd.loc["y2011", "n_days"] == len(y2011)


def test_worst_regime_excludes_full_and_finds_min_sharpe() -> None:
    idx = pd.date_range("2007-01-01", "2023-12-31", freq="B", tz="UTC")
    rng = np.random.default_rng(2)
    returns = pd.Series(rng.normal(0.001, 0.005, len(idx)), index=idx)
    # Force the COVID window deeply negative so it is the worst Sharpe.
    covid_mask = (idx >= pd.Timestamp("2020-02-01", tz="UTC")) & (
        idx <= pd.Timestamp("2020-04-30", tz="UTC")
    )
    returns[covid_mask] = rng.normal(-0.01, 0.005, int(covid_mask.sum()))

    bd = regime_breakdown(returns)
    worst = worst_regime(bd)
    assert worst == "covid_2020"
    assert worst != "full"


def test_default_regimes_cover_the_three_stress_windows() -> None:
    assert set(DEFAULT_REGIMES) == {"gfc_2008", "covid_2020", "hike_2022"}
    for start, end in DEFAULT_REGIMES.values():
        # ISO date strings, parseable, start before end.
        assert pd.Timestamp(start) < pd.Timestamp(end)
