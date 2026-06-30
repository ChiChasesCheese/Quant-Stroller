"""Tests-as-spec for Garleanu-Pedersen dynamic trading (JF 2013, Propositions 2 & 4).

"Aim in front of the target, trade partially towards the aim." The cost-aware, principled
cousin of `turnover_blend` (a fixed-lambda EMA): here the trade rate is *derived* from the
cost/risk/discount trade-off, and the aim down-weights fast-decaying signals. Exact closed
forms verified against the paper's own worked example (gamma=0.5, lambda=2, rho=0.05).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.dynamic_trading import (
    gp_aim_scale,
    gp_position_path,
    gp_trade_rate,
)


# ---- trade rate (Proposition 2, eq. 9) --------------------------------------


def test_trade_rate_matches_the_papers_worked_example() -> None:
    # gamma=0.5, lambda=2, rho=0.05 -> a/lambda = 0.378844 (computed from eq. 9)
    assert abs(gp_trade_rate(0.5, 2.0, 0.05) - 0.378844) < 1e-5


def test_trade_rate_is_between_zero_and_one() -> None:
    for g in (0.1, 1.0, 5.0):
        for lam in (0.5, 2.0, 50.0):
            r = gp_trade_rate(g, lam, 0.05)
            assert 0.0 < r < 1.0


def test_higher_costs_slow_trading() -> None:
    assert gp_trade_rate(0.5, 50.0, 0.05) < gp_trade_rate(0.5, 2.0, 0.05)


def test_higher_risk_aversion_speeds_trading() -> None:
    assert gp_trade_rate(2.0, 2.0, 0.05) > gp_trade_rate(0.5, 2.0, 0.05)


def test_costless_limit_jumps_straight_to_target() -> None:
    assert gp_trade_rate(0.5, 1e-9, 0.05) > 0.999  # no friction -> trade fully each step


# ---- aim alpha-decay scaling (Proposition 4, eq. 15) ------------------------


def test_permanent_signal_keeps_full_weight() -> None:
    assert abs(gp_aim_scale(0.0, 0.5, 2.0, 0.05) - 1.0) < 1e-12  # phi=0 -> no down-weight


def test_aim_scale_matches_the_papers_worked_example() -> None:
    assert abs(gp_aim_scale(0.1, 0.5, 2.0, 0.05) - 0.868404) < 1e-5
    assert abs(gp_aim_scale(0.4, 0.5, 2.0, 0.05) - 0.622607) < 1e-5


def test_faster_decay_gets_less_weight() -> None:
    # the headline of Proposition 4: trade more aggressively on persistent signals
    slow = gp_aim_scale(0.05, 0.5, 2.0, 0.05)
    fast = gp_aim_scale(0.8, 0.5, 2.0, 0.05)
    assert slow > fast
    assert 0.0 < fast < slow < 1.0


# ---- position path (the deployable recursion, eq. 10) -----------------------


def _target() -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=50, freq="B", tz="UTC")
    rng = np.random.default_rng(3)
    return pd.DataFrame(rng.normal(0, 1, (50, 3)), index=idx, columns=list("abc"))


def test_position_path_preserves_shape_and_is_causal() -> None:
    target = _target()
    path = gp_position_path(target, gamma=0.5, lam=2.0, rho=0.05)
    assert path.shape == target.shape
    # first step starts from a flat book: x_0 = rate * aim_0
    rate = gp_trade_rate(0.5, 2.0, 0.05)
    assert np.allclose(path.iloc[0].to_numpy(), rate * target.iloc[0].to_numpy())


def test_costless_path_tracks_the_target() -> None:
    target = _target()
    path = gp_position_path(target, gamma=0.5, lam=1e-9, rho=0.05)
    assert np.allclose(path.to_numpy(), target.to_numpy(), atol=1e-4)


def test_costly_path_lags_the_target() -> None:
    target = _target()
    slow = gp_position_path(target, gamma=0.5, lam=50.0, rho=0.05)
    fast = gp_position_path(target, gamma=0.5, lam=2.0, rho=0.05)
    # higher costs -> book stays further from the target (more sluggish)
    assert (slow - target).abs().mean().mean() > (fast - target).abs().mean().mean()


def test_decay_scaling_shrinks_fast_signal_targets() -> None:
    target = _target()
    decay = pd.Series({"a": 0.02, "b": 0.4, "c": 0.9})  # c mean-reverts fastest
    scaled = gp_position_path(target, gamma=0.5, lam=2.0, rho=0.05, decay=decay)
    plain = gp_position_path(target, gamma=0.5, lam=2.0, rho=0.05)
    # the fast-decay column is pulled toward a smaller aim than the slow one
    ratio_c = scaled["c"].abs().sum() / plain["c"].abs().sum()
    ratio_a = scaled["a"].abs().sum() / plain["a"].abs().sum()
    assert ratio_c < ratio_a < 1.0
