"""Risk-model-aware constrained portfolio optimizer — the F1 final slice.

Given an ``alpha`` (expected-return / score per name for one date) and a fitted
:class:`quant.risk.FactorModel`, build the target book that maximizes risk-adjusted alpha
subject to factor/dollar neutrality and gross/position caps.

The direction is the analytic mean-variance solution ``inv(Sigma) @ alpha`` projected onto
the neutral subspace ``{w : C'w = 0}`` (``C`` = the intercept and/or factor-exposure columns we
neutralize). Because the projection is exact (a Lagrange equality constraint), the book has
*exactly* zero net dollar / factor exposure. The result is then scaled to a gross budget and
clipped to a per-name cap.

Dependency-light (numpy/pandas). The gross/position caps are applied as a final projection,
so with a per-name cap active the neutrality is approximate (a full inequality-constrained QP
— e.g. via ``cvxpy`` behind a flag — is the exact-joint refinement, deferred).

:func:`constrained_mean_variance` is that refinement's sibling for the constraints POCS cannot
express jointly: a general turnover budget ``Σ|wᵢ - w_prevᵢ| ≤ τ`` and an optional factor-
exposure budget box ``|Bᵀw| ≤ c`` (plus the same neutrality / gross / per-name box, all
enforced jointly). It needs a real convex-QP solver, so it lazy-imports ``cvxpy`` from the
optional ``[opt]`` extra; the core module stays numpy/pandas-only.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from quant.risk.factor_model import FactorModel


def _factor_budget_caps(budget: Mapping[str, float] | float, factor_names: list[str]) -> np.ndarray:
    """Broadcast/validate a budget spec into per-factor caps (``inf`` = uncapped).

    Mirrors ``quant.portfolio.factor_risk._budget_vector`` so the QP path stays free of a
    risk→portfolio import cycle; unknown names and negative caps raise.
    """
    if isinstance(budget, Mapping):
        unknown = set(budget) - set(factor_names)
        if unknown:
            raise ValueError(f"budget names unknown factors: {sorted(unknown)}")
        caps = np.array([float(budget.get(str(f), np.inf)) for f in factor_names], dtype=float)
    else:
        caps = np.full(len(factor_names), float(budget))
    if np.isnan(caps).any() or (caps < 0.0).any():
        raise ValueError("budget caps must be >= 0")
    return caps


def optimize_portfolio(
    alpha: pd.Series,
    model: FactorModel,
    *,
    date: pd.Timestamp | None = None,
    factor_neutral: bool = True,
    dollar_neutral: bool = True,
    gross: float = 1.0,
    max_position: float | None = None,
    iters: int = 0,
) -> pd.Series:
    """Maximize risk-adjusted alpha under neutrality + caps for a single date.

    Args:
        alpha: ``(names -> score)`` expected returns / signal for the target date. Names with
            NaN alpha (or missing risk-model coverage) are excluded and returned as 0.
        model: a fitted :class:`FactorModel` supplying ``Σ = B F B' + D`` and exposures.
        date: exposure/covariance date; defaults to the model's latest.
        factor_neutral: enforce ``Bᵀw = 0`` (no net style/sector bet).
        dollar_neutral: enforce ``Σ wᵢ = 0`` (long-short, cash-neutral).
        gross: target gross exposure ``Σ|wᵢ|`` after scaling.
        max_position: optional per-name cap ``|wᵢ| ≤ max_position`` (final clip).
        iters: with a per-name cap, ``iters=0`` (default) clips ONCE after the exact neutral
            projection — so caps hold but the clip perturbs neutrality. ``iters>0`` runs that
            many rounds of alternating projection (project to the neutral subspace, then clip),
            i.e. POCS, so caps AND neutrality both hold to tolerance — a dependency-free stand-in
            for a joint inequality-QP. No effect without a cap.

    Returns:
        Target weights as a Series over ``alpha``'s index (0 for excluded names).
    """
    names = alpha.dropna().index
    out = pd.Series(0.0, index=alpha.index)
    if len(names) == 0:
        return out

    when = date if date is not None else model.exposures[model.factor_names[0]].index[-1]
    sigma = model.covariance(names, when).to_numpy(dtype=float)
    a = alpha.reindex(names).to_numpy(dtype=float)
    x = np.linalg.solve(sigma, a)  # inv(Sigma) @ alpha — the unconstrained max-Sharpe direction

    # Build the constraint columns C we neutralize against.
    cols: list[np.ndarray] = []
    if dollar_neutral:
        cols.append(np.ones(len(names)))
    if factor_neutral:
        for f in model.factor_names:
            expo = model.exposures[f].reindex(columns=names).loc[when]
            cols.append(np.nan_to_num(expo.to_numpy(dtype=float)))
    if cols:
        c = np.column_stack(cols)  # N x M
        sinv_c = np.linalg.solve(sigma, c)  # Σ^-1 C (Σ is SPD, always solvable)
        # w = x - Σ^-1 C (Cᵀ Σ^-1 C)^+ Cᵀ x  → exactly satisfies Cᵀw = 0.
        # lstsq (minimum-norm), NOT solve: a COLLINEAR constraint set (e.g. a constant factor
        # duplicating the dollar-neutral ones-column) makes CᵀΣ⁻¹C singular — whether solve
        # then raises or returns garbage depends on the LAPACK backend (OpenBLAS raises,
        # Accelerate happened not to). Redundant constraints span the same subspace, so the
        # minimum-norm multiplier gives the identical, correct projection.
        lam, *_ = np.linalg.lstsq(c.T @ sinv_c, c.T @ x, rcond=None)
        x = x - sinv_c @ lam

    gross_now = float(np.abs(x).sum())
    if gross_now > 0:
        x = x / gross_now * gross
    if max_position is not None:
        x = np.clip(x, -max_position, max_position)
        # POCS: alternate projecting onto the neutral subspace {C'w=0} and the box {|w|<=cap}
        # so both hold to tolerance (a single clip above breaks neutrality when the cap binds).
        if iters > 0 and cols:
            # Euclidean projector onto {C'w=0}; lstsq for the same collinearity reason.
            ctc_inv_ct, *_ = np.linalg.lstsq(c.T @ c, c.T, rcond=None)
            for _ in range(iters):
                x = x - c @ (ctc_inv_ct @ x)
                x = np.clip(x, -max_position, max_position)

    out.loc[names] = x
    return out


def constrained_mean_variance(
    alpha: pd.Series,
    model: FactorModel,
    *,
    w_prev: pd.Series,
    max_turnover: float | None = None,
    date: pd.Timestamp | None = None,
    factor_neutral: bool = False,
    factor_budget: Mapping[str, float] | float | None = None,
    dollar_neutral: bool = True,
    gross: float = 1.0,
    max_position: float | None = None,
    risk_aversion: float = 1.0,
) -> pd.Series:
    """Turnover-constrained mean-variance QP for a single date (cvxpy, ``[opt]`` extra).

    Solves ``min ½·risk_aversion·wᵀΣw - alphaᵀw`` subject to (each optional):
    ``Σwᵢ = 0`` (dollar_neutral), ``Bᵀw = 0`` (factor_neutral), ``|Bᵀw| ≤ c``
    (factor_budget), ``Σ|wᵢ| ≤ gross``, ``|wᵢ| ≤ max_position``, and the turnover budget
    ``Σ|wᵢ - w_prevᵢ| ≤ max_turnover``. The absolute-value constraints are the standard
    convex reformulation (cvxpy ``norm1`` / ``abs``, i.e. buy/sell legs and signed box),
    so the problem stays a convex QP and all constraints hold **jointly** at the optimum
    — unlike :func:`optimize_portfolio`'s sequential POCS projections.

    ``factor_budget`` is the QP twin of :func:`quant.portfolio.factor_risk.factor_budget_cap`
    (spec §3 path b): a scalar broadcasts to every factor; a ``{factor: cap}`` mapping
    leaves omitted factors uncapped. ``factor_budget=0`` reproduces ``factor_neutral=True``.
    ``factor_neutral`` and ``factor_budget`` are mutually exclusive.

    Note the two deliberate differences from :func:`optimize_portfolio`: ``gross`` is an
    inequality budget here (not a post-hoc rescale), and sizing comes from ``risk_aversion``
    (POCS fixes only the direction and rescales; with ``risk_aversion`` set to the ratio of
    the projected direction's gross to the budget, ``max_turnover=None`` reproduces the
    POCS solution exactly — see ``tests/risk/test_constrained_mv.py``).

    Args:
        alpha: ``(names -> score)`` expected returns for the target date. Names with NaN
            alpha are excluded and returned as 0, as in :func:`optimize_portfolio`.
        model: a fitted :class:`FactorModel` supplying ``Σ = B F B' + D`` and exposures.
        w_prev: current book. Reindexed onto the optimized names, missing names as 0;
            names outside ``alpha``'s index are dropped (their liquidation is not charged
            against the turnover budget — the optimizer only sees ``alpha``'s universe).
        max_turnover: one-way turnover budget ``Σ|wᵢ - w_prevᵢ| ≤ τ``; ``None`` drops the
            constraint entirely.
        date: exposure/covariance date; defaults to the model's latest.
        factor_neutral: enforce ``Bᵀw = 0`` (no net style/sector bet).
        factor_budget: optional per-factor exposure box ``|Bᵀw| ≤ c`` (scalar or mapping).
        dollar_neutral: enforce ``Σ wᵢ = 0`` (long-short, cash-neutral).
        gross: gross-exposure budget ``Σ|wᵢ| ≤ gross``.
        max_position: optional per-name box ``|wᵢ| ≤ max_position``.
        risk_aversion: the gamma in ``½·gamma·wᵀΣw``; larger → smaller book.

    Returns:
        Target weights as a Series over ``alpha``'s index (0 for excluded names).

    Raises:
        RuntimeError: cvxpy is not installed (``uv sync --extra opt``).
        ValueError: the declared constraints are infeasible (or the solver fails), or
            ``factor_neutral`` and ``factor_budget`` are both set.
    """
    if factor_neutral and factor_budget is not None:
        raise ValueError(
            "factor_neutral and factor_budget are mutually exclusive; "
            "use factor_budget=0 for full neutralization via the box, or factor_neutral=True"
        )
    # Validate the budget spec before touching cvxpy so CI (no [opt]) still exercises the
    # reject paths; caps are reused below when building the QP.
    budget_caps: np.ndarray | None = None
    if factor_budget is not None:
        budget_caps = _factor_budget_caps(factor_budget, list(model.factor_names))
    try:
        import cvxpy
    except ImportError as exc:
        raise RuntimeError(
            "constrained_mean_variance needs cvxpy; run `uv sync --extra opt` to enable it."
        ) from exc
    # CI type-checks WITHOUT the [opt] extra (cvxpy → Any via ignore_missing_imports), while
    # local dev with cvxpy sees its PARTIAL stubs (norm1/Problem.solve untyped). Pin the
    # module to Any so mypy reaches the same verdict in both environments.
    cp: Any = cvxpy

    names = alpha.dropna().index
    out = pd.Series(0.0, index=alpha.index)
    if len(names) == 0:
        return out

    when = date if date is not None else model.exposures[model.factor_names[0]].index[-1]
    sigma = model.covariance(names, when).to_numpy(dtype=float)
    mu = alpha.reindex(names).to_numpy(dtype=float)
    w0 = w_prev.reindex(names).fillna(0.0).to_numpy(dtype=float)

    w = cp.Variable(len(names))
    # psd_wrap: Σ = B F B' + D is PSD by construction; skip cvxpy's numerical eigencheck,
    # which can spuriously reject it at float precision.
    objective = cp.Minimize(0.5 * risk_aversion * cp.quad_form(w, cp.psd_wrap(sigma)) - mu @ w)
    constraints = [cp.norm1(w) <= gross]
    if dollar_neutral:
        constraints.append(cp.sum(w) == 0)
    if factor_neutral:
        for f in model.factor_names:
            expo = model.exposures[f].reindex(columns=names).loc[when]
            constraints.append(np.nan_to_num(expo.to_numpy(dtype=float)) @ w == 0)
    elif budget_caps is not None:
        for f, cap in zip(model.factor_names, budget_caps, strict=True):
            if not np.isfinite(cap):
                continue
            expo = model.exposures[f].reindex(columns=names).loc[when]
            b = np.nan_to_num(expo.to_numpy(dtype=float))
            constraints.append(cp.abs(b @ w) <= float(cap))
    if max_position is not None:
        constraints.append(cp.abs(w) <= max_position)
    if max_turnover is not None:
        constraints.append(cp.norm1(w - w0) <= max_turnover)

    problem = cp.Problem(objective, constraints)
    # Single-date book-sized QPs are tiny; run Clarabel well past its defaults so the
    # constraints hold to ~1e-8 and the POCS-reduction identity holds to ~1e-6.
    problem.solve(solver=cp.CLARABEL, tol_gap_abs=1e-11, tol_gap_rel=1e-11, tol_feas=1e-11)
    if problem.status not in (cp.OPTIMAL, cp.OPTIMAL_INACCURATE):
        raise ValueError(
            f"constrained_mean_variance: solver status {problem.status!r} — the declared "
            "constraints are infeasible/unbounded (e.g. max_turnover too tight to reach a "
            "feasible book from w_prev)."
        )
    out.loc[names] = np.asarray(w.value, dtype=float)
    return out
