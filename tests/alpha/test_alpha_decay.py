"""Tests-as-spec for alpha decay estimation — how fast a signal loses its edge.

The OU / AR(1) half-life: regress a signal on its own lag, recover the persistence rho, and
report the half-life (periods for the signal to decay halfway) and the continuous decay rate
phi = -ln(rho). This closes the loop with the Garleanu-Pedersen trader, whose gp_aim_scale(phi)
*consumes* exactly this decay rate — slower-decaying (more persistent) signals get more weight.
Verified by recovering the half-life of synthetic AR(1) series with known rho.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from quant.alpha.decay import half_life, mean_reversion_speed
from quant.portfolio.dynamic_trading import gp_aim_scale


def _ar1(rho: float, n: int = 40000, seed: int = 0) -> pd.Series:
    rng = np.random.default_rng(seed)
    eps = rng.normal(0.0, 1.0, n)
    s = np.empty(n)
    s[0] = 0.0
    for t in range(1, n):
        s[t] = rho * s[t - 1] + eps[t]
    idx = pd.date_range("2000-01-01", periods=n, freq="D")
    return pd.Series(s, index=idx)


def test_half_life_recovers_the_ar1_value() -> None:
    # exact discrete AR(1) half-life is ln(2)/(-ln(rho))
    for rho in (0.5, 0.9, 0.95):
        expected = math.log(2) / (-math.log(rho))
        got = half_life(_ar1(rho))
        assert abs(got - expected) / expected < 0.1  # within 10% on a long sample


def test_faster_decay_means_shorter_half_life() -> None:
    assert half_life(_ar1(0.5)) < half_life(_ar1(0.9))


def test_a_random_walk_has_no_finite_half_life() -> None:
    # rho ~ 1 (non-mean-reverting) -> the signal never decays back
    hl = half_life(_ar1(0.999, n=20000))
    assert hl > 100.0 or math.isinf(hl)


def test_mean_reversion_speed_is_consistent_with_half_life() -> None:
    s = _ar1(0.9)
    phi = mean_reversion_speed(s)
    assert phi > 0.0
    assert abs(half_life(s) - math.log(2) / phi) < 1e-9  # half_life == ln(2)/phi exactly


def test_speed_feeds_the_garleanu_pedersen_aim_weight() -> None:
    # a persistent signal (slow decay, small phi) keeps more aim weight than a fleeting one
    phi_slow = mean_reversion_speed(_ar1(0.95))
    phi_fast = mean_reversion_speed(_ar1(0.5))
    assert phi_slow < phi_fast  # higher rho -> slower decay -> smaller phi
    w_slow = gp_aim_scale(phi_slow, gamma=0.5, lam=2.0, rho=0.05)
    w_fast = gp_aim_scale(phi_fast, gamma=0.5, lam=2.0, rho=0.05)
    assert w_slow > w_fast  # the persistent signal is traded more aggressively


def test_constant_signal_does_not_crash() -> None:
    flat = pd.Series(3.0, index=pd.date_range("2020-01-01", periods=50, freq="D"))
    assert math.isinf(half_life(flat))  # no variance -> no identifiable reversion
    assert mean_reversion_speed(flat) == 0.0
