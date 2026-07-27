"""Macro indicator pure functions: math + strict causality. No I/O."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.macro.indicators import (
    credit_spread_proxy,
    macro_risk_off_score,
    macro_risk_state,
    net_variance_carry,
    realized_variance,
    realized_volatility,
    rolling_z,
    short_variance_carry,
    term_spread,
    variance_risk_premium,
    vol_term_structure,
)


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")


def test_term_spread_subtracts() -> None:
    long = pd.Series([4.4, 4.5], index=_idx(2))
    short = pd.Series([4.0, 4.7], index=_idx(2))
    s = term_spread(long, short)
    assert s.tolist() == pytest.approx([0.4, -0.2])  # second day inverted


def test_vol_term_structure_ratio_contango_vs_backwardation() -> None:
    vix = pd.Series([15.0, 30.0], index=_idx(2))  # near
    vix3m = pd.Series([18.0, 24.0], index=_idx(2))  # far
    ts = vol_term_structure(vix, vix3m)
    assert ts.iloc[0] == pytest.approx(1.2)  # far > near -> contango (calm)
    assert ts.iloc[1] == pytest.approx(0.8)  # near spikes over far -> backwardation (stress)


def test_realized_volatility_of_constant_return_is_zero() -> None:
    rets = pd.Series([0.01] * 30, index=_idx(30))
    vol = realized_volatility(rets, window=20)
    assert vol.dropna().iloc[-1] == pytest.approx(0.0, abs=1e-12)


def test_realized_variance_is_vol_squared_annualized() -> None:
    rng = np.random.default_rng(0)
    rets = pd.Series(rng.normal(0, 0.01, 300), index=_idx(300))
    var = realized_variance(rets, window=21, periods_per_year=252)
    vol = realized_volatility(rets, window=21, periods_per_year=252)
    assert var.dropna().iloc[-1] == pytest.approx((vol.dropna().iloc[-1]) ** 2)
    # ~ (0.01^2 * 252) for unit-ish vol
    assert var.dropna().iloc[-1] == pytest.approx(0.01**2 * 252, rel=0.4)


def test_variance_risk_premium_formula() -> None:
    vix = pd.Series([20.0], index=_idx(1))  # 20% implied vol -> implied var 0.04
    rv = pd.Series([0.02], index=_idx(1))
    vrp = variance_risk_premium(vix, rv)
    assert vrp.iloc[0] == pytest.approx(0.04 - 0.02)


def test_short_variance_carry_collects_premium_when_realized_is_calm() -> None:
    # implied 40% annualized, realized dead calm (zero returns): seller keeps the
    # full per-day implied variance every day after the one-bar warm-up.
    idx = _idx(5)
    iv = pd.Series(40.0, index=idx)  # 0.40**2 = 0.16 annualized implied var
    rets = pd.Series(0.0, index=idx)
    carry = short_variance_carry(rets, iv, periods_per_year=365)
    assert np.isnan(carry.iloc[0])  # first day has no lagged implied
    assert carry.iloc[1] == pytest.approx(0.40**2 / 365)


def test_short_variance_carry_pays_out_in_a_vol_spike() -> None:
    # A single -30% crash day makes the realized leg (0.09) dwarf the tiny implied
    # premium: the seller's carry goes sharply negative that day (the left tail).
    idx = _idx(3)
    iv = pd.Series(50.0, index=idx)
    rets = pd.Series([0.0, 0.0, -0.30], index=idx)
    carry = short_variance_carry(rets, iv, periods_per_year=365)
    assert carry.iloc[-1] < 0
    assert carry.iloc[-1] == pytest.approx(0.50**2 / 365 - 0.30**2)


def test_short_variance_carry_is_causal() -> None:
    # Uses only implied at t-1 and return at t: perturbing the LAST implied value
    # cannot change any earlier carry (implied enters lagged).
    idx = _idx(50)
    rng = np.random.default_rng(3)
    iv = pd.Series(rng.uniform(30, 90, 50), index=idx)
    rets = pd.Series(rng.normal(0, 0.03, 50), index=idx)
    base = short_variance_carry(rets, iv)
    iv2 = iv.copy()
    iv2.iloc[-1] = 999.0
    perturbed = short_variance_carry(rets, iv2)
    pd.testing.assert_series_equal(base.iloc[:-1], perturbed.iloc[:-1])


def test_credit_spread_proxy_rises_when_hy_underperforms() -> None:
    idx = _idx(3)
    hyg = pd.Series([80.0, 78.0, 75.0], index=idx)  # HY falling
    lqd = pd.Series([110.0, 110.0, 110.0], index=idx)  # IG flat
    proxy = credit_spread_proxy(hyg, lqd)
    assert proxy.is_monotonic_increasing  # stress proxy rises as HY underperforms


def test_rolling_z_centers_and_scales() -> None:
    s = pd.Series(np.arange(100.0), index=_idx(100))
    z = rolling_z(s, window=20)
    assert abs(z.dropna().mean()) < 5  # finite, no blow-up
    assert z.isna().iloc[0]  # leading window is NaN


def _risk_regime_series() -> tuple[pd.Series, pd.Series, pd.Series]:
    """Calm first half (steep curve, low VIX, tight credit) -> stressed second half,
    with noise so the rolling z-scores are well-defined throughout (real series are
    never piecewise-constant)."""
    idx = _idx(500)
    rng = np.random.default_rng(7)
    spread = pd.Series(np.linspace(2.0, -1.0, 500) + rng.normal(0, 0.05, 500), index=idx)
    vix = pd.Series(np.linspace(12.0, 34.0, 500) + rng.normal(0, 1.0, 500), index=idx)
    credit = pd.Series(np.linspace(0.0, 0.30, 500) + rng.normal(0, 0.005, 500), index=idx)
    return spread, vix, credit


def test_macro_risk_off_score_in_unit_interval() -> None:
    spread, vix, credit = _risk_regime_series()
    score = macro_risk_off_score(spread, vix, credit)
    valid = score.dropna()
    assert ((valid >= 0) & (valid <= 1)).all()
    # late (inverted + high vix + wide credit) is more risk-off than early
    assert valid.iloc[-1] > valid.iloc[0]


def test_macro_risk_state_is_boolean_and_inverse_of_high_score() -> None:
    spread, vix, credit = _risk_regime_series()
    state = macro_risk_state(spread, vix, credit)
    assert state.dropna().map(lambda v: v in (True, False)).all()
    assert not bool(state.iloc[-1])  # risk-off at the end


def test_macro_risk_state_is_causal() -> None:
    # Changing only the LAST observation must not alter any earlier state value:
    # every input is shift(1)-ed and uses trailing windows.
    idx = _idx(400)
    rng = np.random.default_rng(1)
    spread = pd.Series(rng.normal(0.5, 1, 400), index=idx)
    vix = pd.Series(rng.uniform(10, 40, 400), index=idx)
    credit = pd.Series(np.cumsum(rng.normal(0, 0.01, 400)), index=idx)

    base = macro_risk_state(spread, vix, credit)
    spread2 = spread.copy()
    spread2.iloc[-1] += 100.0  # perturb the future only
    vix2 = vix.copy()
    vix2.iloc[-1] = 99.0
    perturbed = macro_risk_state(spread2, vix2, credit)

    pd.testing.assert_series_equal(base.iloc[:-1], perturbed.iloc[:-1])


def test_net_variance_carry_charges_the_spread_on_the_implied_level() -> None:
    """The seller sells at the BID, not mid — and premium is quadratic in vol, so a vol-point
    haircut must bite on the LEVEL, not be subtracted from the PnL afterwards (qs-y1na.5)."""
    idx = pd.date_range("2024-01-01", periods=5, freq="D", tz="UTC")
    iv = pd.Series([60.0] * 5, index=idx)  # flat 60-vol
    rets = pd.Series([0.0] * 5, index=idx)  # no realized move: PnL is the collected premium

    gross = short_variance_carry(rets, iv, periods_per_year=365).dropna()
    net = net_variance_carry(rets, iv, vol_spread_points=2.0, periods_per_year=365).dropna()

    # sold at 58 instead of 60 => the premium given up is QUADRATIC in the haircut
    expected = (0.58**2 - 0.60**2) / 365
    assert np.allclose((net - gross).to_numpy(), expected)
    assert (net < gross).all()


def test_net_variance_carry_zero_friction_matches_the_naked_carry() -> None:
    idx = pd.date_range("2024-01-01", periods=6, freq="D", tz="UTC")
    iv = pd.Series([50, 55, 60, 58, 52, 49], index=idx, dtype=float)
    rets = pd.Series([0.01, -0.02, 0.03, -0.01, 0.0, 0.02], index=idx)
    pd.testing.assert_series_equal(
        short_variance_carry(rets, iv, periods_per_year=365),
        net_variance_carry(rets, iv, vol_spread_points=0.0, periods_per_year=365),
    )


def test_net_variance_carry_cannot_sell_negative_variance() -> None:
    # a haircut wider than the quoted vol clamps the level at zero — never a negative strike
    idx = pd.date_range("2024-01-01", periods=4, freq="D", tz="UTC")
    iv = pd.Series([5.0] * 4, index=idx)
    rets = pd.Series([0.0] * 4, index=idx)
    net = net_variance_carry(rets, iv, vol_spread_points=20.0, periods_per_year=365).dropna()
    assert (net <= 0.0).all() and net.notna().all()
