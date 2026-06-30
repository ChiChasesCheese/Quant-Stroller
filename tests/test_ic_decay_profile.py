"""Tests-as-spec for the IC decay profile — how predictive power fades with holding horizon.

Distinct from the signal's own AR(1) half-life: this measures the cross-sectional IC of a
forecast against the return realized h periods *later*, for a range of h. The profile decays
as h grows, and where it falls off tells you the signal's natural holding horizon. Verified by
constructing returns whose dependence on the forecast is strong at h=1 and weaker at h=2.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.decay import ic_decay_profile


def _forecast_and_returns() -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(0)
    t, n = 600, 30
    names = [f"s{i}" for i in range(n)]
    idx = pd.date_range("2020-01-01", periods=t, freq="B")
    f = pd.DataFrame(rng.normal(size=(t, n)), index=idx, columns=names)
    # return at row r depends strongly on forecast 1 step back, weakly on 2 steps back
    fv = f.to_numpy()
    noise = rng.normal(0, 0.5, (t, n))
    r = np.zeros((t, n))
    r[1:] += 0.8 * fv[:-1]   # forecast at t predicts return at t+1 strongly
    r[2:] += 0.3 * fv[:-2]   # ...and t+2 weakly
    r += noise
    return f, pd.DataFrame(r, index=idx, columns=names)


def test_profile_is_indexed_by_horizon() -> None:
    f, r = _forecast_and_returns()
    prof = ic_decay_profile(f, r, [1, 2, 3])
    assert list(prof.index) == [1, 2, 3]
    assert prof.notna().all()


def test_ic_decays_with_horizon() -> None:
    f, r = _forecast_and_returns()
    prof = ic_decay_profile(f, r, [1, 2, 3])
    assert prof[1] > prof[2] > prof[3]          # predictive power fades with horizon
    assert prof[1] > 0.2                          # strong at h=1
    assert abs(prof[3]) < 0.1                     # essentially gone by h=3


def test_horizon_one_matches_a_direct_lagged_ic() -> None:
    # IC at h=1 should equal the information_coefficient of forecast vs the next bar's return
    from quant.alpha.breadth import information_coefficient

    f, r = _forecast_and_returns()
    prof = ic_decay_profile(f, r, [1])
    direct = information_coefficient(f.iloc[:-1], r.iloc[1:].set_axis(f.index[:-1]))
    assert abs(prof[1] - direct) < 1e-9


def test_spearman_method_is_accepted() -> None:
    f, r = _forecast_and_returns()
    prof = ic_decay_profile(f, r, [1, 2], method="spearman")
    assert prof[1] > prof[2]


def test_nonpositive_horizons_are_ignored() -> None:
    f, r = _forecast_and_returns()
    prof = ic_decay_profile(f, r, [0, -1, 1, 2])
    assert list(prof.index) == [1, 2]  # only valid forward horizons survive


def test_empty_horizons_returns_empty() -> None:
    f, r = _forecast_and_returns()
    prof = ic_decay_profile(f, r, [])
    assert prof.empty
