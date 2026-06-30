"""Optimal execution — the Almgren-Chriss liquidation schedule.

Selling a large position all at once pays huge market impact; spreading it out exposes you
to price risk while you wait. Almgren-Chriss (2000) frames the trade-off as a mean-variance
problem — minimize ``E[cost] + risk_aversion * Var[cost]`` — and solves it in closed form: the
optimal holdings trajectory is a ``sinh`` curve that interpolates between two extremes. With
no risk aversion you trade uniformly (TWAP, pure impact minimization); as risk aversion rises
you sell faster up front to cut your exposure to price moves. This is the canonical schedule a
central execution desk runs underneath the pod book's target weights.

Pure function — no I/O, no venue coupling — so it composes with the cost models in
``quant.backtest.costs`` / ``slippage`` and the brokers in ``quant.broker``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class ExecutionSchedule:
    """An optimal liquidation plan.

    ``holdings`` is the position remaining at each of the ``n_periods + 1`` time grid points
    (``holdings[0]`` = the full position, ``holdings[-1]`` = 0). ``trades`` is the
    ``n_periods`` shares to sell in each interval (``trades[j] = holdings[j] - holdings[j+1]``).
    """

    holdings: np.ndarray
    trades: np.ndarray


def optimal_execution_trajectory(
    total_shares: float,
    *,
    n_periods: int,
    volatility: float,
    temporary_impact: float,
    risk_aversion: float = 0.0,
    horizon: float = 1.0,
) -> ExecutionSchedule:
    """Almgren-Chriss optimal liquidation trajectory for ``total_shares`` over ``n_periods``.

    ``volatility`` is the per-unit-time price volatility, ``temporary_impact`` the temporary
    market-impact coefficient (cost per unit trading *rate*), and ``risk_aversion`` the
    mean-variance trade-off (0 = risk-neutral). The decay rate is ``kappa = sqrt(risk_aversion
    * volatility^2 / temporary_impact)``; ``kappa -> 0`` recovers the linear (TWAP) path, larger
    ``kappa`` front-loads the schedule. Returns the holdings grid and the per-interval trades.
    """
    if n_periods < 1:
        raise ValueError("n_periods must be >= 1")
    if temporary_impact <= 0.0 or horizon <= 0.0:
        raise ValueError("temporary_impact and horizon must be positive")

    total_time = horizon
    tau = total_time / n_periods
    grid = np.arange(n_periods + 1, dtype=float) * tau  # t_0 .. t_N
    kappa_sq = risk_aversion * volatility**2 / temporary_impact
    if kappa_sq <= 0.0:
        holdings = total_shares * (1.0 - grid / total_time)  # risk-neutral -> TWAP (linear)
    else:
        # The *discrete* Almgren-Chriss dispersion relation, cosh(kappa*tau) = 1 +
        # lambda*sigma^2*tau^2 / (2*eta), makes the trajectory the EXACT minimizer of the
        # discrete cost (impact + risk_aversion*holding-variance); the continuous limit
        # sqrt(lambda*sigma^2/eta) is only approximately optimal on a coarse grid.
        kappa = float(np.arccosh(1.0 + kappa_sq * tau**2 / 2.0) / tau)
        # past kappa*T ~ 50 the schedule is already fully front-loaded (sell everything in the
        # first interval); clip to keep sinh in float range so extreme risk aversion can't
        # overflow to NaN — this changes nothing behaviorally.
        kappa = min(kappa, 50.0 / total_time)
        holdings = total_shares * np.sinh(kappa * (total_time - grid)) / np.sinh(kappa * total_time)

    holdings[0] = total_shares  # pin the endpoints exactly (guard float drift)
    holdings[-1] = 0.0
    trades = -np.diff(holdings)  # shares sold each interval (positive for a liquidation)
    return ExecutionSchedule(holdings=holdings, trades=trades)
