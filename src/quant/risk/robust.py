"""Robust portfolio construction under estimation uncertainty — the mean-CVaR path.

Plug-in mean-variance treats sample moments as truth; the robust alternatives either
resample the inputs (Michaud) or optimize a tail statistic that is linear in the scenario
set (mean-CVaR). This module ships the second: minimize the empirical CVaR of portfolio
loss over an explicit scenario matrix via the Rockafellar & Uryasev (2000) linear program

    min over (w, zeta, z):  zeta + 1/((1-alpha) S) * sum_s z_s
    s.t.  z_s >= -r_s' w - zeta,  z_s >= 0            (one pair per scenario)
          sum(w) = 1 (or 0 if dollar-neutral),  mu' w >= target,  box bounds on w.

Deliberately dependency-free: the LP is solved exactly with ``scipy.optimize.linprog``
(HiGHS) — cvxpy is NOT introduced for this path. Scenarios are whatever you feed in
(historical returns, bootstrap draws, stress paths), which is exactly where the
estimation-uncertainty robustness comes from.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import linprog


def mean_cvar_portfolio(
    scenarios: pd.DataFrame,
    *,
    alpha: float = 0.95,
    target_return: float | None = None,
    dollar_neutral: bool = False,
    bounds: tuple[float, float] = (0.0, 1.0),
) -> pd.Series:
    """Minimize empirical CVaR_alpha of portfolio loss over a scenario matrix (RU LP).

    Args:
        scenarios: ``(S scenarios x N assets)`` return matrix, equiprobable rows —
            historical returns, bootstrap draws, or stress paths. NaNs are rejected
            (drop or fill upstream; silently imputing here would distort the tail).
        alpha: CVaR confidence level in (0, 1); 0.95 = average of the worst 5% losses.
        target_return: optional required expected return ``mu' w >= target_return``
            with ``mu`` = scenario mean per asset. Raises ``ValueError`` if it makes
            the LP infeasible (no silent fallback).
        dollar_neutral: budget ``sum(w) = 0`` (long-short, cash-neutral) instead of
            the default fully-invested ``sum(w) = 1``. Pair with a symmetric box,
            e.g. ``bounds=(-1.0, 1.0)`` — the default long-only box only admits w = 0.
        bounds: per-asset box ``lo <= w_i <= hi`` applied to every asset.

    Returns:
        Weights indexed like ``scenarios.columns``, with the optimum recorded in
        ``.attrs``: ``var`` (the optimal zeta = empirical VaR_alpha of the loss),
        ``cvar`` (the objective = empirical CVaR_alpha) and ``expected_return``
        (``mu' w``) — so gates can assert the CVaR identity without re-solving.
    """
    if not 0.0 < alpha < 1.0:
        raise ValueError(f"alpha must be in (0, 1), got {alpha}")
    if scenarios.empty:
        raise ValueError("scenarios is empty — need at least one scenario and one asset")
    r = scenarios.to_numpy(dtype=float)
    if np.isnan(r).any():
        raise ValueError("scenarios contains NaN — drop or fill upstream, not here")
    lo, hi = bounds
    if lo > hi:
        raise ValueError(f"bounds lower {lo} exceeds upper {hi}")

    n_scen, n_assets = r.shape
    # Variables x = [w (N), zeta (1), z (S)].
    cost = np.concatenate(
        [np.zeros(n_assets), [1.0], np.full(n_scen, 1.0 / ((1.0 - alpha) * n_scen))]
    )
    # z_s >= -r_s' w - zeta  <=>  -r_s' w - zeta - z_s <= 0.
    a_ub = np.hstack([-r, -np.ones((n_scen, 1)), -np.eye(n_scen)])
    b_ub = np.zeros(n_scen)
    mu = r.mean(axis=0)
    if target_return is not None:
        # mu' w >= target  <=>  -mu' w <= -target.
        a_ub = np.vstack([a_ub, np.concatenate([-mu, np.zeros(1 + n_scen)])])
        b_ub = np.append(b_ub, -float(target_return))
    a_eq = np.concatenate([np.ones(n_assets), np.zeros(1 + n_scen)])[None, :]
    b_eq = np.array([0.0 if dollar_neutral else 1.0])
    var_bounds = [(lo, hi)] * n_assets + [(None, None)] + [(0.0, None)] * n_scen

    res = linprog(
        cost, A_ub=a_ub, b_ub=b_ub, A_eq=a_eq, b_eq=b_eq, bounds=var_bounds, method="highs"
    )
    if not res.success:
        raise ValueError(
            "mean-CVaR LP has no solution "
            f"({'infeasible' if res.status == 2 else 'unbounded' if res.status == 3 else 'failed'}): "
            f"check target_return / bounds / budget compatibility. HiGHS: {res.message}"
        )

    weights = pd.Series(res.x[:n_assets], index=scenarios.columns, name="weight")
    weights.attrs["var"] = float(res.x[n_assets])
    weights.attrs["cvar"] = float(res.fun)
    weights.attrs["expected_return"] = float(mu @ res.x[:n_assets])
    return weights
