"""macro_vol_forecast: a forward-aware vol estimate that boosts in macro risk-off."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.macro.indicators import macro_vol_forecast, realized_volatility


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")


def test_risk_off_boosts_vol_estimate() -> None:
    idx = _idx(60)
    rng = np.random.default_rng(0)
    rets = pd.Series(rng.normal(0, 0.01, 60), index=idx)
    risk_off = pd.Series(False, index=idx)
    risk_off.iloc[40:] = True

    fc = macro_vol_forecast(rets, risk_off, window=21, boost=0.5)
    rv = realized_volatility(rets, window=21)
    # risk-on bar: forecast == realized; risk-off bar: forecast == realized * (1+boost)
    on, off = 35, 50
    assert fc.iloc[on] == rv.iloc[on]
    assert fc.iloc[off] == rv.iloc[off] * 1.5


def test_unknown_state_no_boost() -> None:
    idx = _idx(40)
    rets = pd.Series(0.01, index=idx)
    risk_off = pd.Series(np.nan, index=idx, dtype="object")  # warmup / unknown
    fc = macro_vol_forecast(rets, risk_off, window=21, boost=0.5)
    rv = realized_volatility(rets, window=21)
    pd.testing.assert_series_equal(fc.dropna(), rv.dropna())


def test_macro_vol_forecast_is_causal() -> None:
    idx = _idx(80)
    rng = np.random.default_rng(1)
    rets = pd.Series(rng.normal(0, 0.01, 80), index=idx)
    risk_off = pd.Series(rng.integers(0, 2, 80).astype(bool), index=idx)

    base = macro_vol_forecast(rets, risk_off, window=21, boost=0.5)
    rets2 = rets.copy()
    rets2.iloc[-1] += 5.0  # perturb the future only
    ro2 = risk_off.copy()
    ro2.iloc[-1] = not bool(ro2.iloc[-1])
    perturbed = macro_vol_forecast(rets2, ro2, window=21, boost=0.5)
    pd.testing.assert_series_equal(base.iloc[:-1], perturbed.iloc[:-1])
