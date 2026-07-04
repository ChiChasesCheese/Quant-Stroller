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
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.risk.factor_model import FactorModel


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
