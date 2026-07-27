"""Black-Scholes pricing/greeks core: analytic identities, no I/O (tests-as-spec)."""

from __future__ import annotations

import importlib.util

import numpy as np
import pytest

from quant.data.options.black_scholes import (
    black_scholes_greeks,
    black_scholes_price,
    implied_vol,
)

#: IV inversion delegates to the ``[options]`` extra (vollib); pricing/greeks do not.
needs_vollib = pytest.mark.skipif(
    importlib.util.find_spec("vollib") is None,
    reason="[options] extra absent — install with `uv sync --extra options`",
)


def test_put_call_parity() -> None:
    # C - P = S - K e^{-rT} for any sigma/strike.
    s, k, t, sig, r = 100.0, 110.0, 0.5, 0.8, 0.03
    c = black_scholes_price(s, k, t, sig, is_call=True, r=r)
    p = black_scholes_price(s, k, t, sig, is_call=False, r=r)
    assert float(c - p) == pytest.approx(s - k * np.exp(-r * t), rel=1e-9)


def test_atm_forward_call_delta_near_half() -> None:
    # Black-76 (forward=spot, r=0): ATM call delta = N(sigma*sqrt(t)/2), just above 0.5.
    g = black_scholes_greeks(100.0, 100.0, 0.25, 0.6, is_call=True, r=0.0)
    assert 0.5 < float(g.delta) < 0.60


def test_call_put_delta_differ_by_one() -> None:
    # delta_call - delta_put = 1 (r=0 forward measure).
    gc = black_scholes_greeks(100.0, 95.0, 0.3, 0.7, is_call=True, r=0.0)
    gp = black_scholes_greeks(100.0, 95.0, 0.3, 0.7, is_call=False, r=0.0)
    assert float(gc.delta - gp.delta) == pytest.approx(1.0, abs=1e-9)


def test_gamma_and_vega_positive_and_right_agnostic() -> None:
    gc = black_scholes_greeks(100.0, 105.0, 0.4, 0.5, is_call=True)
    gp = black_scholes_greeks(100.0, 105.0, 0.4, 0.5, is_call=False)
    assert float(gc.gamma) > 0 and float(gc.vega) > 0
    assert float(gc.gamma) == pytest.approx(float(gp.gamma))  # same for call/put
    assert float(gc.vega) == pytest.approx(float(gp.vega))


def test_long_option_theta_is_negative() -> None:
    g = black_scholes_greeks(100.0, 100.0, 0.5, 0.8, is_call=True, r=0.0)
    assert float(g.theta) < 0  # time decay bleeds a long option


@needs_vollib
def test_implied_vol_round_trips_price() -> None:
    # price at a known sigma, invert, recover sigma — across moneyness and both rights.
    for k in (80.0, 100.0, 130.0):
        for is_call in (True, False):
            true_sig = 0.65
            px = black_scholes_price(100.0, k, 0.5, true_sig, is_call=is_call, r=0.01)
            got = implied_vol(100.0, k, 0.5, px, is_call=is_call, r=0.01)
            assert float(got) == pytest.approx(true_sig, abs=1e-4)


#: Short-dated, high-vol wings — the region a crypto book actually quotes around an event.
#: Each row is (strike, year-fraction, true sigma, is_call) with forward = 100. The premium
#: is generated FROM ``true_sig``, so ``true_sig`` is independent ground truth, not a
#: re-derivation of whatever the solver does. Every one of these carries a quotable premium
#: (>= 1e-4 of the forward), yet a fixed-iteration vega-Newton seeded at sigma0=0.8 sees
#: vega ~ 1e-21 at its seed, takes a zero step, and silently returns the SEED as the answer.
_WING_CASES = [
    (150.0, 1.0 / 365.0, 3.0, True),  # 1d 150% OTM call at 300% vol -> premium 0.0297
    (200.0, 1.0 / 365.0, 4.0, True),  # 1d far OTM call at 400% vol  -> premium 0.0036
    (50.0, 1.0 / 365.0, 4.0, False),  # 1d far OTM put  at 400% vol  -> premium 0.0018
    (150.0, 1.0 / 365.0, 2.0, True),  # 1d OTM call at 200% vol      -> premium 0.00016
]


@needs_vollib
@pytest.mark.parametrize(("strike", "t", "true_sig", "is_call"), _WING_CASES)
def test_implied_vol_inverts_short_dated_high_vol_wings(
    strike: float, t: float, true_sig: float, is_call: bool
) -> None:
    px = black_scholes_price(100.0, strike, t, true_sig, is_call=is_call, r=0.0)
    assert float(px) > 1e-4  # a real quote, not a numerically-dead contract
    got = implied_vol(100.0, strike, t, px, is_call=is_call, r=0.0)
    assert float(got) == pytest.approx(true_sig, abs=1e-6)


@needs_vollib
def test_implied_vol_is_nan_where_no_arbitrage_free_solution_exists() -> None:
    # No sigma reproduces these premia, so the answer is "no vol", not a clipped number that
    # downstream code would mistake for a 0.01%-vol or 500%-vol quote. Matches the sibling
    # inverter ``quant.alpha.cn_option_variance.implied_vol``, which already returns NaN.
    assert np.isnan(implied_vol(100.0, 90.0, 0.5, 5.0, is_call=True))  # below intrinsic (10)
    assert np.isnan(implied_vol(100.0, 90.0, 0.5, 101.0, is_call=True))  # above the forward
    assert np.isnan(implied_vol(100.0, 100.0, 0.5, 0.0, is_call=True))  # no premium
    assert np.isnan(implied_vol(100.0, 100.0, 0.0, 5.0, is_call=True))  # already expired


@needs_vollib
def test_implied_vol_is_vectorized_and_isolates_bad_elements() -> None:
    # One arbitrage-violating row must not raise nor poison its neighbours: a chain is
    # inverted as one array, so the bad element goes NaN and the good ones stay exact.
    strikes = np.array([80.0, 100.0, 120.0, 100.0])
    prices = np.asarray(black_scholes_price(100.0, strikes, 0.25, 0.7, is_call=True, r=0.0))
    prices[-1] = 500.0  # far above the forward — unsolvable
    got = implied_vol(100.0, strikes, 0.25, prices, is_call=True, r=0.0)
    assert got.shape == strikes.shape
    np.testing.assert_allclose(got[:3], 0.7, atol=1e-9)
    assert np.isnan(got[-1])


def test_vectorized_over_a_strike_ladder() -> None:
    strikes = np.array([80.0, 90.0, 100.0, 110.0, 120.0])
    g = black_scholes_greeks(100.0, strikes, 0.3, 0.7, is_call=True, r=0.0)
    assert g.delta.shape == strikes.shape
    # call delta is monotonically decreasing in strike
    assert np.all(np.diff(g.delta) < 0)
