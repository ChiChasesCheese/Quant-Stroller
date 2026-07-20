"""Robust portfolio construction under estimation uncertainty.

Two complementary paths:

1. **mean-CVaR** (:func:`mean_cvar_portfolio`) — Rockafellar & Uryasev (2000) LP over an
   explicit scenario matrix, solved with ``scipy.optimize.linprog`` (HiGHS). Dependency-free.
2. **Michaud resampled frontier** (:func:`resampled_frontier`) — Monte-Carlo resample
   ``(μ, Σ)``, solve a long-only mean-variance frontier per draw, average weights by rank.
   The long-only min-variance step is a convex QP, so it lazy-imports ``cvxpy`` from the
   optional ``[opt]`` extra (Clarabel); scipy LP cannot express the quadratic objective,
   and SLSQP was rejected for weak determinism (see qs-s9g deferral / qs-4m3).
"""

from __future__ import annotations

from typing import Any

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


def _require_cvxpy() -> Any:
    try:
        import cvxpy
    except ImportError as exc:
        raise RuntimeError(
            "long-only QP needs cvxpy; run `uv sync --extra opt` to enable it ([opt] extra)."
        ) from exc
    # CI type-checks WITHOUT [opt] (cvxpy → Any via ignore_missing_imports); local installs
    # see PARTIAL stubs. Pin to Any so mypy agrees in both environments.
    return cvxpy


def long_only_min_variance(
    sigma: pd.DataFrame,
    *,
    mu: pd.Series | None = None,
    target_return: float | None = None,
) -> pd.Series:
    """Long-only global / target-return min-variance via cvxpy QP (``[opt]`` extra).

    Solves ``min wᵀΣw`` s.t. ``Σw = 1``, ``w ≥ 0``, and optionally ``μᵀw ≥ target_return``.
    This is the QP Michaud resampling needs at each draw — scipy ``linprog`` cannot express
    the quadratic objective.

    Args:
        sigma: asset covariance (square, labels aligned).
        mu: expected returns; required when ``target_return`` is set.
        target_return: optional required portfolio return.

    Returns:
        Fully-invested long-only weights indexed like ``sigma.columns``.

    Raises:
        RuntimeError: cvxpy is not installed.
        ValueError: inputs misaligned / infeasible.
    """
    cp = _require_cvxpy()
    names = sigma.columns.intersection(sigma.index)
    if len(names) == 0:
        raise ValueError("sigma has no usable names after index/column intersection")
    sigma_m = sigma.loc[names, names].to_numpy(dtype=float)
    if np.isnan(sigma_m).any():
        raise ValueError("sigma contains NaN — drop or fill upstream, not here")
    if not np.allclose(sigma_m, sigma_m.T, atol=1e-10):
        raise ValueError("sigma must be symmetric")

    n = len(names)
    w = cp.Variable(n)
    # psd_wrap: skip numerical eigencheck that can spuriously reject near-PSD sample covs.
    objective = cp.Minimize(cp.quad_form(w, cp.psd_wrap(sigma_m)))
    constraints: list[Any] = [cp.sum(w) == 1, w >= 0]
    if target_return is not None:
        if mu is None:
            raise ValueError("mu is required when target_return is set")
        mu_v = mu.reindex(names).to_numpy(dtype=float)
        if np.isnan(mu_v).any():
            raise ValueError("mu contains NaN for sigma names")
        constraints.append(mu_v @ w >= float(target_return))

    problem = cp.Problem(objective, constraints)
    problem.solve(solver=cp.CLARABEL, tol_gap_abs=1e-11, tol_gap_rel=1e-11, tol_feas=1e-11)
    if problem.status not in (cp.OPTIMAL, cp.OPTIMAL_INACCURATE) or w.value is None:
        raise ValueError(
            f"long_only_min_variance: solver status {problem.status!r} — check target_return "
            "/ PSD sigma feasibility."
        )
    return pd.Series(np.asarray(w.value, dtype=float), index=names, name="weight")


def _resample_moments(
    mu: np.ndarray,
    chol: np.ndarray,
    sample_size: int,
    rng: np.random.Generator,
) -> tuple[np.ndarray, np.ndarray]:
    """Parametric Michaud draw: μ* ~ N(μ, Σ/T), Σ* ~ Wishart(T, Σ/T) with mean Σ."""
    n = mu.shape[0]
    mu_i = mu + (chol @ rng.standard_normal(n)) / np.sqrt(sample_size)
    z = rng.standard_normal((sample_size, n))
    sigma_i = chol @ (z.T @ z) @ chol.T / sample_size
    return mu_i, 0.5 * (sigma_i + sigma_i.T)


def _frontier_weights(
    mu: np.ndarray,
    sigma: np.ndarray,
    names: pd.Index,
    n_points: int,
) -> np.ndarray:
    """Long-only MV frontier weights for one draw: rows = ranks (min-var → max-return)."""
    sigma_df = pd.DataFrame(sigma, index=names, columns=names)
    mu_s = pd.Series(mu, index=names)
    gmv = np.asarray(long_only_min_variance(sigma_df).to_numpy(dtype=float), dtype=float)
    if n_points == 1:
        return np.asarray(gmv[None, :], dtype=float)

    gmv_ret = float(mu @ gmv)
    max_ret = float(mu.max())
    # Under long-only + Σw=1 the max-return corner is 100% in argmax(μ).
    targets = np.linspace(gmv_ret, max_ret, n_points)
    out = np.empty((n_points, len(names)), dtype=float)
    out[0] = gmv
    for i, r_star in enumerate(targets[1:], start=1):
        if r_star <= gmv_ret + 1e-15:
            out[i] = gmv
            continue
        try:
            out[i] = long_only_min_variance(
                sigma_df, mu=mu_s, target_return=float(r_star)
            ).to_numpy(dtype=float)
        except ValueError:
            # Numerical edge at the max-return corner — pin to the single-asset book.
            w = np.zeros(len(names), dtype=float)
            w[int(np.argmax(mu))] = 1.0
            out[i] = w
    return out


def resampled_frontier(
    mu: pd.Series,
    sigma: pd.DataFrame,
    *,
    n_draws: int = 500,
    n_points: int = 20,
    sample_size: int = 60,
    seed: int,
) -> pd.DataFrame:
    """Michaud resampled efficient frontier (long-only QP per draw, ``[opt]`` / cvxpy).

    For each draw ``i``: sample ``(μᵢ, Σᵢ)`` from the parametric sampling distribution
    (MVN for means, Wishart for covariances given ``sample_size``), solve the long-only
    mean-variance frontier at ``n_points`` ranks from GMVP to max-return, then average
    weights across draws at each rank. Randomness is ``seed``-driven for bitwise
    reproducibility of the returned frame.

    Args:
        mu: expected-return vector.
        sigma: covariance matrix (labels aligned with ``mu``).
        n_draws: Monte-Carlo draws of ``(μ, Σ)``.
        n_points: frontier ranks per draw (row 0 = min-variance end).
        sample_size: implied sample size ``T`` for the Wishart / MVN sampling law.
        seed: required RNG seed (no default — reproducibility gate).

    Returns:
        ``(n_points x N)`` DataFrame of averaged long-only weights; columns = asset names,
        row 0 = resampled GMVP.

    Raises:
        RuntimeError: cvxpy is not installed (``uv sync --extra opt``).
        ValueError: bad ``seed`` / ``sample_size`` / ``n_draws`` / ``n_points`` / inputs.
    """
    if seed is None:
        raise ValueError("seed is required for reproducible Michaud resampling")
    if n_draws < 1:
        raise ValueError(f"n_draws must be >= 1, got {n_draws}")
    if n_points < 1:
        raise ValueError(f"n_points must be >= 1, got {n_points}")
    if sample_size < 2:
        raise ValueError(f"sample_size (T) must be >= 2, got {sample_size}")

    # Touch cvxpy early so missing-[opt] fails before the MC loop.
    _require_cvxpy()

    names = mu.dropna().index.intersection(sigma.columns).intersection(sigma.index)
    if len(names) == 0:
        raise ValueError("mu/sigma have no overlapping finite names")
    mu_v = mu.reindex(names).to_numpy(dtype=float)
    sigma_m = sigma.loc[names, names].to_numpy(dtype=float)
    if np.isnan(sigma_m).any():
        raise ValueError("sigma contains NaN — drop or fill upstream, not here")
    if not np.allclose(sigma_m, sigma_m.T, atol=1e-10):
        raise ValueError("sigma must be symmetric")

    # Mild ridge so near-collinear fixtures stay Cholesky-able under float noise.
    jitter = 1e-12 * float(np.trace(sigma_m) / len(names))
    chol = np.linalg.cholesky(sigma_m + jitter * np.eye(len(names)))

    rng = np.random.default_rng(seed)
    acc = np.zeros((n_points, len(names)), dtype=float)
    for _ in range(n_draws):
        mu_i, sigma_i = _resample_moments(mu_v, chol, sample_size, rng)
        acc += _frontier_weights(mu_i, sigma_i, names, n_points)
    acc /= float(n_draws)
    # Clip tiny negatives from solver tolerance; renormalize budget.
    acc = np.clip(acc, 0.0, None)
    acc /= acc.sum(axis=1, keepdims=True)
    return pd.DataFrame(acc, columns=names)
