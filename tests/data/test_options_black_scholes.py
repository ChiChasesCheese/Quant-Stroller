"""Black-Scholes pricing/greeks core: analytic identities, no I/O (tests-as-spec)."""

from __future__ import annotations

import numpy as np
import pytest

from quant.data.options.black_scholes import (
    black_scholes_greeks,
    black_scholes_price,
    implied_vol,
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


def test_implied_vol_round_trips_price() -> None:
    # price at a known sigma, invert, recover sigma — across moneyness and both rights.
    for k in (80.0, 100.0, 130.0):
        for is_call in (True, False):
            true_sig = 0.65
            px = black_scholes_price(100.0, k, 0.5, true_sig, is_call=is_call, r=0.01)
            got = implied_vol(100.0, k, 0.5, px, is_call=is_call, r=0.01)
            assert float(got) == pytest.approx(true_sig, abs=1e-4)


def test_vectorized_over_a_strike_ladder() -> None:
    strikes = np.array([80.0, 90.0, 100.0, 110.0, 120.0])
    g = black_scholes_greeks(100.0, strikes, 0.3, 0.7, is_call=True, r=0.0)
    assert g.delta.shape == strikes.shape
    # call delta is monotonically decreasing in strike
    assert np.all(np.diff(g.delta) < 0)
