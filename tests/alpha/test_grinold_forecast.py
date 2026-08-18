"""Tests-as-spec for Grinold's forecasting rule — turn a raw signal into a return forecast.

"Alpha is volatility times IC times score" (Grinold-Kahn): a refined expected residual return
is `alpha_i = vol_i · IC · z_i`, where `z` is the cross-sectionally standardized signal. It is
the bridge the repo was missing — it *measures* IC but didn't *use* it to scale a forecast that
mean_variance / kelly can consume. Higher skill (IC) and higher volatility scale the bet up.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.forecast import grinold_forecast


def _scores() -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=3, freq="B")
    return pd.DataFrame(
        [[1.0, 2.0, 3.0, 4.0], [4.0, 1.0, 2.0, 3.0], [2.0, 3.0, 4.0, 1.0]],
        index=idx,
        columns=list("abcd"),
    )


def test_forecast_equals_vol_times_ic_times_zscore() -> None:
    scores = _scores()
    vol = pd.Series([0.1, 0.2, 0.15, 0.3], index=list("abcd"))
    z = scores.sub(scores.mean(axis=1), axis=0).div(scores.std(axis=1, ddof=0), axis=0)
    expected = z.mul(vol, axis=1) * 0.05
    out = grinold_forecast(scores, ic=0.05, vol=vol)
    assert np.allclose(out.to_numpy(), expected.to_numpy())


def test_zero_ic_gives_zero_forecast() -> None:
    out = grinold_forecast(_scores(), ic=0.0, vol=pd.Series(0.2, index=list("abcd")))
    assert np.allclose(out.to_numpy(), 0.0)


def test_forecast_scales_linearly_with_ic() -> None:
    vol = pd.Series(0.2, index=list("abcd"))
    a = grinold_forecast(_scores(), ic=0.03, vol=vol)
    b = grinold_forecast(_scores(), ic=0.06, vol=vol)
    assert np.allclose(b.to_numpy(), 2.0 * a.to_numpy())


def test_higher_vol_name_gets_a_bigger_forecast_for_the_same_score() -> None:
    # two names with the same standardized score but different vol -> forecast scales with vol
    idx = pd.date_range("2020-01-01", periods=1, freq="B")
    scores = pd.DataFrame([[1.0, -1.0, 1.0, -1.0]], index=idx, columns=list("abcd"))
    vol = pd.Series([0.1, 0.1, 0.4, 0.4], index=list("abcd"))  # c has the same z as a, 4x vol
    out = grinold_forecast(scores, ic=0.05, vol=vol)
    assert abs(out.iloc[0]["c"]) > abs(out.iloc[0]["a"])
    assert abs(out.iloc[0]["c"] / out.iloc[0]["a"] - 4.0) < 1e-9


def test_forecast_is_cross_sectionally_demeaned() -> None:
    out = grinold_forecast(_scores(), ic=0.05, vol=pd.Series(0.2, index=list("abcd")))
    assert np.allclose(out.sum(axis=1).to_numpy(), 0.0, atol=1e-9)  # z-scoring removes the mean


def test_time_varying_vol_panel_is_accepted() -> None:
    scores = _scores()
    vol_panel = pd.DataFrame(0.2, index=scores.index, columns=scores.columns)
    vol_panel.iloc[0] = 0.4
    out = grinold_forecast(scores, ic=0.05, vol=vol_panel)
    # first row used 0.4 vol, later rows 0.2 -> first-row magnitudes are twice the per-z scale
    z = scores.sub(scores.mean(axis=1), axis=0).div(scores.std(axis=1, ddof=0), axis=0)
    assert np.allclose(out.iloc[0].to_numpy(), (z.iloc[0] * 0.4 * 0.05).to_numpy())


def test_constant_score_row_is_safe() -> None:
    idx = pd.date_range("2020-01-01", periods=1, freq="B")
    flat = pd.DataFrame([[5.0, 5.0, 5.0]], index=idx, columns=list("abc"))
    out = grinold_forecast(flat, ic=0.05, vol=pd.Series(0.2, index=list("abc")))
    assert np.isfinite(out.to_numpy()).all()  # zero cross-sectional dispersion -> 0, not NaN
    assert np.allclose(out.to_numpy(), 0.0)
