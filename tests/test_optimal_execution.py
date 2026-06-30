"""Tests-as-spec for Almgren-Chriss optimal execution (the execution-layer scheduler)."""

from __future__ import annotations

import numpy as np

from quant.execution.optimal_execution import ExecutionSchedule, optimal_execution_trajectory


def test_risk_neutral_is_twap() -> None:
    # zero risk aversion -> minimize impact only -> trade uniformly over time (TWAP)
    sched = optimal_execution_trajectory(
        1000.0, n_periods=10, volatility=0.02, temporary_impact=1e-6, risk_aversion=0.0
    )
    assert isinstance(sched, ExecutionSchedule)
    assert np.allclose(sched.trades, 100.0)  # equal slices
    assert np.allclose(np.diff(sched.holdings), -100.0)  # linearly drawn down


def test_risk_averse_front_loads() -> None:
    # high risk aversion -> sell faster up front to cut exposure to price risk
    sched = optimal_execution_trajectory(
        1000.0, n_periods=10, volatility=0.05, temporary_impact=1e-7, risk_aversion=2.0
    )
    assert sched.trades[0] > sched.trades[-1]  # front-loaded
    # and strictly more front-loaded than TWAP's flat 100
    assert sched.trades[0] > 100.0


def test_trajectory_endpoints_and_conservation() -> None:
    sched = optimal_execution_trajectory(
        500.0, n_periods=20, volatility=0.03, temporary_impact=1e-6, risk_aversion=1.0
    )
    assert sched.holdings[0] == 500.0  # start holding the full position
    assert sched.holdings[-1] == 0.0  # fully liquidated by the horizon
    assert abs(sched.trades.sum() - 500.0) < 1e-9  # every share is traded
    assert (sched.trades >= -1e-12).all()  # monotone liquidation (no buying back)


def test_extreme_risk_aversion_stays_finite_and_front_loaded() -> None:
    # very high kappa would overflow sinh -> NaN; the schedule must stay finite and saturate
    # to "sell almost everything immediately"
    sched = optimal_execution_trajectory(
        1000.0, n_periods=20, volatility=5.0, temporary_impact=1e-12, risk_aversion=1e6
    )
    assert np.isfinite(sched.trades).all()
    assert abs(sched.trades.sum() - 1000.0) < 1e-6  # still conserves the position
    assert sched.trades[0] > 900.0  # fully front-loaded


def test_single_period_dumps_everything() -> None:
    sched = optimal_execution_trajectory(
        300.0, n_periods=1, volatility=0.02, temporary_impact=1e-6, risk_aversion=1.0
    )
    assert sched.trades.shape == (1,)
    assert abs(sched.trades[0] - 300.0) < 1e-9


def test_trajectory_minimizes_the_discrete_almgren_chriss_objective() -> None:
    # the schedule must be the *exact* minimizer of the discrete A-C cost
    # (impact cost + risk_aversion * holding variance), not just the right shape
    x, n, sigma, eta, lam, horizon = 1000.0, 12, 0.02, 1e-6, 1.0, 1.0
    tau = horizon / n
    sched = optimal_execution_trajectory(
        x, n_periods=n, volatility=sigma, temporary_impact=eta, risk_aversion=lam, horizon=horizon
    )

    def cost(holdings: np.ndarray) -> float:
        trades = -np.diff(holdings)
        impact = (eta / tau) * float(np.sum(trades**2))
        risk = lam * sigma**2 * tau * float(np.sum(holdings[1:-1] ** 2))
        return impact + risk

    opt = cost(sched.holdings)
    rng = np.random.default_rng(0)
    for _ in range(3000):  # no endpoint-preserving perturbation beats it
        h = sched.holdings.copy()
        h[1:-1] += rng.normal(0, 5.0, n - 1)
        assert cost(h) >= opt - 1e-9


def test_invalid_arguments_raise() -> None:
    import pytest

    with pytest.raises(ValueError):
        optimal_execution_trajectory(100.0, n_periods=0, volatility=0.02, temporary_impact=1e-6)
    with pytest.raises(ValueError):
        optimal_execution_trajectory(100.0, n_periods=5, volatility=0.02, temporary_impact=0.0)
