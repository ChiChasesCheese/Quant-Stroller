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

import warnings
from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from quant.risk.factor_model import FactorModel

# Below this conditioning ratio, constrained_mean_variance's QP is expected to degenerate
# into a corner (few-name) solution rather than a diversified book — see
# `_corner_solution_kappa` and qs-5qi for the derivation/calibration.
_CORNER_KAPPA_WARN = 0.1

# auto_scale_risk_aversion's target: kappa == 1.0 is the EXACT point (not a heuristic) where
# the gross budget stops binding at all -- the QP's unconstrained-in-gross optimum lands
# precisely on the L1 ball, i.e. the last point before the LP-vertex-truncation mechanism can
# engage. Scaling all the way here (rather than just past the warn threshold) is what actually
# fixes a corner solution rather than merely making it a slightly-less-degenerate one.
_CORNER_KAPPA_AUTOSCALE_TARGET = 1.0

# Solver fallback order for constrained_mean_variance: defence-in-depth for genuine solver
# crashes/non-convergence, SECONDARY to the scale guard above (qs-5qi found the dominant
# failure mode was caller-side scaling producing corner solutions / genuine infeasibility,
# not solver fragility — see `_solve_with_fallback`).
_FALLBACK_SOLVERS = ("CLARABEL", "OSQP", "SCS")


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


def _corner_solution_kappa(
    mu: np.ndarray, sigma: np.ndarray, cols: list[np.ndarray], gross: float, risk_aversion: float
) -> float:
    """Conditioning ratio that predicts a corner (few-name) constrained_mean_variance solution.

    ``kappa = risk_aversion * gross / ||x||_1``, where ``x = Σ⁻¹·mu`` projected onto the
    declared equality-neutral subspace ({dollar,factor}_neutral) — the exact same analytic
    direction :func:`optimize_portfolio` uses. ``kappa == 1`` is the precise point where the
    ``Σ|wᵢ| ≤ gross`` budget stops binding: the QP's unconstrained optimum ``x / risk_aversion``
    lands exactly on the budget. Below that, the budget binds, and the smaller kappa is, the
    more the (risk-blind-by-comparison) QP degenerates toward an LP vertex — a handful of names
    pinned at the gross/box boundary rather than a diversified book.

    This is the qs-5qi root cause made numeric: a z-scored alpha (``mu`` ~ O(1)) against a raw
    daily Σ (diag ~ O(1e-4)) at ``risk_aversion=1.0`` gives kappa orders of magnitude below
    ``_CORNER_KAPPA_WARN`` — the risk term is negligible next to the alpha term, so the QP is
    effectively an LP over the L1 ball. Calibrated empirically at 100/350/700 synthetic names
    (see the qs-5qi reproduction): kappa ~ 0.1 already predicts under ~20% of names held.
    """
    x = np.linalg.solve(sigma, mu)
    if cols:
        c = np.column_stack(cols)
        sinv_c = np.linalg.solve(sigma, c)
        lam, *_ = np.linalg.lstsq(c.T @ sinv_c, c.T @ x, rcond=None)
        x = x - sinv_c @ lam
    x_norm = float(np.abs(x).sum())
    if x_norm <= 0.0:
        return float("inf")  # no signal in the neutral subspace -> nothing corner-prone to warn
    return risk_aversion * gross / x_norm


def _solve_with_fallback(problem: Any, cp: Any) -> tuple[Any, str]:
    """Solve ``problem`` trying CLARABEL, then OSQP, then SCS; return ``(status, note)``.

    Defence-in-depth ONLY (see qs-5qi): the scale guard above is the primary fix for the
    corner-solution failure mode this ticket investigated, and at realistic Σ scale the
    residual solver failure rate the audit reproduced was low. This fallback exists for
    genuine solver crashes / non-convergence, not to paper over ill-conditioned inputs.

    A clean ``INFEASIBLE`` verdict from any solver is trusted immediately and returned as-is
    — a weaker solver retried on a genuinely infeasible QP cannot make it feasible, and
    treating INFEASIBLE as "keep trying" risks a later solver's numerical noise masking a
    true infeasibility. Any other non-optimal status, or a raised exception (e.g. cvxpy's
    ``SolverError``), falls through to the next solver in the chain.
    """
    attempts: list[str] = []
    status = None
    for name in _FALLBACK_SOLVERS:
        solver = getattr(cp, name, None)
        if solver is None:
            continue
        try:
            kwargs: dict[str, Any] = {"solver": solver}
            if name == "CLARABEL":
                # Single-date book-sized QPs are tiny; run well past Clarabel's defaults so
                # the constraints hold to ~1e-8 and the POCS-reduction identity to ~1e-6.
                kwargs.update(tol_gap_abs=1e-11, tol_gap_rel=1e-11, tol_feas=1e-11)
            problem.solve(**kwargs)
        except Exception as exc:  # cvxpy SolverError or a backend-specific failure
            attempts.append(f"{name} raised {type(exc).__name__}: {exc}")
            continue
        status = problem.status
        if status in (cp.OPTIMAL, cp.OPTIMAL_INACCURATE, cp.INFEASIBLE):
            return status, name
        attempts.append(f"{name} status={status}")
    return status, f"no solver converged ({'; '.join(attempts)})"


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
    auto_scale_risk_aversion: bool = False,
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

    **Scale matters (qs-5qi).** ``risk_aversion`` and ``Σ`` must be in consistent units: the
    objective is ``½·risk_aversion·wᵀΣw - alphaᵀw``, so if ``alpha`` is a cross-sectional
    z-score (O(1)) while ``Σ`` is a raw **daily** covariance (diag ~O(1e-4)), the risk term is
    ~10^4x smaller than the alpha term at ``risk_aversion=1.0`` and the QP degenerates into an
    LP over ``{‖w‖₁≤gross, Cᵀw=0}`` — the "optimum" is a vertex (as few as 2 names held out of
    hundreds), NOT a diversified book, and it does not raise: it silently returns something
    meaningless. This function warns (``UserWarning``) when the conditioning ratio
    ``_corner_solution_kappa`` predicts that regime; pass ``auto_scale_risk_aversion=True`` to
    have it correct ``risk_aversion`` for you, or scale ``risk_aversion`` / normalize ``alpha``
    into return units yourself. Solver failures were a secondary, less common symptom of the
    same root cause — see :func:`_solve_with_fallback`.

    **factor_neutral defaults to False (qs-jms / qs-5qi trap).** With the default, a book built
    from a short-biased or long-biased alpha keeps whatever net factor exposure (in particular
    net **beta**) that bias implies — nothing here neutralizes it. An equal-weight long/short
    book has been observed with realized beta from -0.83 to -0.18 under ``factor_neutral=False``
    with no ``factor_budget`` set. Pass ``factor_neutral=True`` (exact ``Bᵀw=0``) or a
    ``factor_budget`` box (e.g. ``{"beta": 0.1}``) explicitly if you need bounded factor
    exposure — do not assume it.

    Args:
        alpha: ``(names -> score)`` expected returns for the target date. Names with NaN
            alpha are excluded and returned as 0, as in :func:`optimize_portfolio`.
        model: a fitted :class:`FactorModel` supplying ``Σ = B F B' + D`` and exposures.
        w_prev: current book. Reindexed onto the optimized names, missing names as 0;
            names outside ``alpha``'s index are dropped (their liquidation is not charged
            against the turnover budget — the optimizer only sees ``alpha``'s universe). If
            the caller instead reindexes a solver-failure fallback book onto a new ``names``
            universe itself (e.g. ``prev.reindex(names).fillna(0.0)``), the same silent-drop
            caveat applies there: positions in names that left the universe are dropped, not
            liquidated against turnover/cost accounting.
        max_turnover: one-way turnover budget ``Σ|wᵢ - w_prevᵢ| ≤ τ``; ``None`` drops the
            constraint entirely.
        date: exposure/covariance date; defaults to the model's latest.
        factor_neutral: enforce ``Bᵀw = 0`` (no net style/sector bet). **Defaults to False** —
            see the beta-reload warning above.
        factor_budget: optional per-factor exposure box ``|Bᵀw| ≤ c`` (scalar or mapping).
        dollar_neutral: enforce ``Σ wᵢ = 0`` (long-short, cash-neutral).
        gross: gross-exposure budget ``Σ|wᵢ| ≤ gross``.
        max_position: optional per-name box ``|wᵢ| ≤ max_position``.
        risk_aversion: the gamma in ``½·gamma·wᵀΣw``; larger → smaller, more diversified book.
            See the scale warning above — the default ``1.0`` is only appropriate when
            ``alpha`` and ``Σ`` are in consistent units.
        auto_scale_risk_aversion: opt-in. When the conditioning-ratio guard predicts a corner
            solution, scale ``risk_aversion`` up to the exact non-binding boundary (kappa=1,
            see ``_CORNER_KAPPA_AUTOSCALE_TARGET``) instead of merely warning (still warns,
            describing the scaling applied). Off by default: this silently changes the
            objective, which callers should opt into deliberately.

    Returns:
        Target weights as a Series over ``alpha``'s index (0 for excluded names).

    Raises:
        RuntimeError: cvxpy is not installed (``uv sync --extra opt``).
        ValueError: the declared constraints are infeasible (or no fallback solver converges),
            or ``factor_neutral`` and ``factor_budget`` are both set.

    Warns:
        UserWarning: ``risk_aversion`` is small enough, relative to ``Σ``'s scale and
            ``gross``, to predict a corner (few-name) solution rather than a diversified book.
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

    # Raw numpy equality-constraint columns, built once: reused for the cvxpy factor-neutral
    # constraint below AND the scale-conditioning guard's analytic direction (the guard mirrors
    # optimize_portfolio's exact Lagrange projection onto {dollar,factor}_neutral).
    neutral_cols: list[np.ndarray] = []
    if dollar_neutral:
        neutral_cols.append(np.ones(len(names)))
    factor_expo: dict[str, np.ndarray] = {}
    if factor_neutral or budget_caps is not None:
        for f in model.factor_names:
            expo = model.exposures[f].reindex(columns=names).loc[when]
            factor_expo[f] = np.nan_to_num(expo.to_numpy(dtype=float))
    if factor_neutral:
        neutral_cols.extend(factor_expo.values())

    if risk_aversion > 0:
        kappa = _corner_solution_kappa(mu, sigma, neutral_cols, gross, risk_aversion)
        if kappa < _CORNER_KAPPA_WARN:
            if auto_scale_risk_aversion:
                scaled = risk_aversion / kappa * _CORNER_KAPPA_AUTOSCALE_TARGET
                warnings.warn(
                    f"constrained_mean_variance: risk_aversion={risk_aversion:g} is small "
                    f"relative to Σ's scale for gross={gross:g} (conditioning ratio "
                    f"kappa={kappa:.4g} < {_CORNER_KAPPA_WARN:g} — see qs-5qi); "
                    f"auto_scale_risk_aversion=True, using risk_aversion={scaled:g} instead.",
                    stacklevel=2,
                )
                risk_aversion = scaled
            else:
                warnings.warn(
                    f"constrained_mean_variance: risk_aversion={risk_aversion:g} is small "
                    f"relative to Σ's scale for gross={gross:g} (conditioning ratio "
                    f"kappa={kappa:.4g} < {_CORNER_KAPPA_WARN:g}) — expect a concentrated "
                    "few-name corner solution, not a diversified book (see qs-5qi). This "
                    "usually means alpha is a z-score (O(1)) while Σ is a raw daily covariance "
                    "(diag ~O(1e-4)): the risk term is negligible next to the alpha term and "
                    "the QP degenerates to an LP vertex. Scale risk_aversion up (roughly by "
                    f"1/kappa ~ {1.0 / kappa:.3g}x), normalize alpha into return units, or "
                    "pass auto_scale_risk_aversion=True.",
                    stacklevel=2,
                )

    w = cp.Variable(len(names))
    # psd_wrap: Σ = B F B' + D is PSD by construction; skip cvxpy's numerical eigencheck,
    # which can spuriously reject it at float precision.
    objective = cp.Minimize(0.5 * risk_aversion * cp.quad_form(w, cp.psd_wrap(sigma)) - mu @ w)
    constraints = [cp.norm1(w) <= gross]
    if dollar_neutral:
        constraints.append(cp.sum(w) == 0)
    if factor_neutral:
        for b in factor_expo.values():
            constraints.append(b @ w == 0)
    elif budget_caps is not None:
        for f, cap in zip(model.factor_names, budget_caps, strict=True):
            if not np.isfinite(cap):
                continue
            constraints.append(cp.abs(factor_expo[f] @ w) <= float(cap))
    if max_position is not None:
        constraints.append(cp.abs(w) <= max_position)
    if max_turnover is not None:
        constraints.append(cp.norm1(w - w0) <= max_turnover)

    problem = cp.Problem(objective, constraints)
    status, solver_note = _solve_with_fallback(problem, cp)
    if status not in (cp.OPTIMAL, cp.OPTIMAL_INACCURATE):
        raise ValueError(
            f"constrained_mean_variance: solver status {status!r} (tried {solver_note}) — the "
            "declared constraints are infeasible/unbounded (e.g. max_turnover too tight to "
            "reach a feasible book from w_prev)."
        )
    out.loc[names] = np.asarray(w.value, dtype=float)
    return out
