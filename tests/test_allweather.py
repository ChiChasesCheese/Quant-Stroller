"""quant.allweather: causal risk parity + vol targeting + the λ-stability monitor.

Synthetic data only, no network. The tests are the spec:
- inverse-vol allocation emerges for uncorrelated sleeves of unequal vol;
- weights at t must not change when the future changes (no lookahead);
- vol targeting hits the target on constant-vol data and respects the leverage cap;
- λ flip-rate is the fraction of annual re-picks that changed value."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.allweather import (
    AllWeatherResult,
    all_weather_book,
    causal_risk_parity,
    lambda_flip_rate,
    vol_target_scale,
)


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2005-01-31", periods=n, freq="ME", tz="UTC")


def _two_sleeves(n: int = 400, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        {
            "calm": 0.01 * rng.standard_normal(n),
            "wild": 0.02 * rng.standard_normal(n),  # exactly 2x the vol
        },
        index=_idx(n),
    )


# ---- causal risk parity ------------------------------------------------------


def test_risk_parity_gives_inverse_vol_weights() -> None:
    sleeves = _two_sleeves()
    w = causal_risk_parity(sleeves, lookback=120, rebalance=12)
    tail = w.dropna().iloc[-24:]
    assert np.allclose(tail.sum(axis=1), 1.0)
    # 1:2 vol -> ~2:1 weights (uncorrelated), i.e. calm ~ 2/3
    assert tail["calm"].mean() == pytest.approx(2.0 / 3.0, abs=0.06)


def test_risk_parity_is_causal_no_lookahead() -> None:
    sleeves = _two_sleeves()
    w_before = causal_risk_parity(sleeves, lookback=120, rebalance=12)
    t = sleeves.index[300]
    mutated = sleeves.copy()
    mutated.loc[mutated.index > t, "wild"] = 0.10  # rewrite the future
    w_after = causal_risk_parity(mutated, lookback=120, rebalance=12)
    pd.testing.assert_frame_equal(w_before.loc[:t], w_after.loc[:t])


def test_risk_parity_warmup_is_nan_and_single_sleeve_is_one() -> None:
    sleeves = _two_sleeves(n=200)
    w = causal_risk_parity(sleeves, lookback=120, rebalance=12)
    assert w.iloc[:120].isna().all().all()  # not enough history yet
    lone = causal_risk_parity(sleeves[["calm"]], lookback=60, rebalance=12)
    assert np.allclose(lone.dropna()["calm"], 1.0)


# ---- vol targeting -----------------------------------------------------------


def test_vol_target_hits_target_on_constant_vol() -> None:
    rng = np.random.default_rng(1)
    r = pd.Series(0.02 * rng.standard_normal(600), index=_idx(600))
    lev = vol_target_scale(r, target_vol=0.10, lookback=36, ppy=12, max_leverage=3.0)
    scaled = r * lev
    realized = float(scaled.dropna().std() * np.sqrt(12))
    assert realized == pytest.approx(0.10, rel=0.15)


def test_vol_target_respects_leverage_cap_and_causality() -> None:
    rng = np.random.default_rng(2)
    r = pd.Series(0.001 * rng.standard_normal(300), index=_idx(300))  # tiny vol
    lev = vol_target_scale(r, target_vol=0.20, lookback=36, ppy=12, max_leverage=2.5)
    assert float(lev.dropna().max()) <= 2.5 + 1e-12
    # causal: leverage at t depends on vol through t-1 only
    mutated = r.copy()
    mutated.iloc[-1] = 5.0
    lev2 = vol_target_scale(mutated, target_vol=0.20, lookback=36, ppy=12, max_leverage=2.5)
    pd.testing.assert_series_equal(lev.iloc[:-1], lev2.iloc[:-1])


# ---- λ-stability monitor -----------------------------------------------------


def test_lambda_flip_rate() -> None:
    stable = pd.Series([300.0, 300.0, 300.0, 1000.0, 1000.0])
    assert lambda_flip_rate(stable) == pytest.approx(0.25)  # 1 change in 4 re-picks
    assert lambda_flip_rate(pd.Series([1000.0])) == 0.0
    flappy = pd.Series([0.0, 1000.0, 0.0, 1000.0])
    assert lambda_flip_rate(flappy) == pytest.approx(1.0)


# ---- the assembled book ------------------------------------------------------


def test_all_weather_book_end_to_end() -> None:
    rng = np.random.default_rng(3)
    n = 400
    sleeves = pd.DataFrame(
        {
            "duration": 0.008 * rng.standard_normal(n) + 0.002,
            "equity": 0.030 * rng.standard_normal(n) + 0.005,
            "alpha": 0.012 * rng.standard_normal(n) + 0.004,
        },
        index=_idx(n),
    )
    res = all_weather_book(
        sleeves, rp_lookback=120, rebalance=12, target_vol=0.10, vol_lookback=36, ppy=12
    )
    assert isinstance(res, AllWeatherResult)
    ok = res.weights.dropna()
    assert np.allclose(ok.sum(axis=1), 1.0)
    # low-vol duration sleeve must carry the largest capital weight
    assert (ok["duration"] > ok["equity"]).all()
    s = res.summary()
    assert set(s) >= {"sharpe", "ann_vol_pct", "max_drawdown_pct", "avg_leverage"}
    assert np.isfinite(s["sharpe"])
    # the scaled book's realized vol should be in the target's neighborhood
    assert s["ann_vol_pct"] == pytest.approx(10.0, rel=0.35)


def test_mid_series_nan_does_not_book_half_the_portfolio() -> None:
    # A sleeve going dark MID-SERIES must invalidate the book for that period —
    # not silently book the remaining sleeves as if the missing leg returned 0.
    sleeves = _two_sleeves(n=300)
    dark = sleeves.index[200]
    sleeves.loc[dark, "wild"] = np.nan
    res = all_weather_book(
        sleeves, rp_lookback=120, rebalance=12, target_vol=0.10, vol_lookback=36, ppy=12
    )
    assert np.isnan(res.book_returns.loc[dark])  # no half-book accounting


def test_zero_vol_history_pins_leverage_at_cap() -> None:
    r = pd.Series(0.0, index=_idx(120))
    lev = vol_target_scale(r, target_vol=0.10, lookback=36, ppy=12, max_leverage=3.0)
    ok = lev.dropna()
    assert (ok <= 3.0 + 1e-12).all()
    assert (ok == 3.0).any()  # 0-vol history -> inf raw leverage -> capped, not inf/crash


def test_weights_constant_between_rebalances() -> None:
    sleeves = _two_sleeves()
    w = causal_risk_parity(sleeves, lookback=120, rebalance=12)
    ok = w.dropna()
    block = ok.iloc[:12]  # one full holding block
    assert (block.nunique() == 1).all()  # held constant until the next re-estimate


def test_lookback_longer_than_sample_yields_empty_book_not_crash() -> None:
    sleeves = _two_sleeves(n=60)
    res = all_weather_book(
        sleeves, rp_lookback=120, rebalance=12, target_vol=0.10, vol_lookback=36, ppy=12
    )
    assert res.book_returns.dropna().empty
    assert np.isnan(res.summary()["sharpe"])  # degrades to NaN, never raises


def test_all_weather_book_handles_late_starting_sleeve() -> None:
    rng = np.random.default_rng(4)
    n = 360
    sleeves = pd.DataFrame(
        {
            "a": 0.01 * rng.standard_normal(n),
            "b": 0.02 * rng.standard_normal(n),
        },
        index=_idx(n),
    )
    sleeves.loc[sleeves.index[:100], "b"] = np.nan  # b starts 100 periods late
    res = all_weather_book(
        sleeves, rp_lookback=120, rebalance=12, target_vol=0.10, vol_lookback=36, ppy=12
    )
    # the book simply starts once every sleeve has enough history — no silent bias
    assert res.book_returns.dropna().index[0] >= sleeves.index[220]
