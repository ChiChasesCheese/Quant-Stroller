"""Portfolio construction: map a signal / risk model into position weights.

Every function is a small pure transform on pandas objects and is *causal* where it
spans time (vol targeting, turnover blending look only at past rows). Cross-sectional
helpers (risk parity, mean-variance) act on a single date's covariance / forecast.
Missing names (NaN) are dropped and reported as zero weight rather than crashing.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def turnover_blend(target: pd.DataFrame, *, lam: float = 0.5) -> pd.DataFrame:
    """Blend each date's target weights toward the previously held book to cut turnover.

    Applies the causal recursion w_t = lam·w_{t-1} + (1 - lam)·target_t (an exponential
    smoother on the *held* weights, not on the raw target). `lam = 0` passes the target
    through unchanged; `lam -> 1` makes the book very sticky, trading a slower response to
    the signal for much lower turnover and the transaction costs that come with it. Only
    past targets feed each weight, so it never looks ahead. NaNs (a name absent from the
    universe on some dates) are treated as a flat 0 position.
    """
    filled = target.fillna(0.0).to_numpy(dtype=float)
    out = np.empty_like(filled)
    for i in range(filled.shape[0]):
        out[i] = filled[i] if i == 0 else lam * out[i - 1] + (1.0 - lam) * filled[i]
    return pd.DataFrame(out, index=target.index, columns=target.columns)


def cap_weights(weights: pd.Series, *, bound: float) -> pd.Series:
    """Enforce a per-name weight cap, redistributing the excess and preserving the total.

    Caps any weight above `bound` and spreads the removed mass *equally* across the names
    still below the cap, iterating until every weight is within `bound` (so a name that was
    pushed over by a redistribution is capped on the next pass). The sum of the weights is
    preserved. This is the 'bound each alpha's contribution' step from combining alphas via
    bounded regression, and the single-name/single-pod concentration limit a central risk
    desk imposes — it stops one dominant alpha or pod from owning the book.

    Assumes non-negative weights. If the cap is infeasible (`bound * n < total`, i.e. you
    cannot keep every name within `bound` at this total), it returns the closest feasible
    vector: equal weights. An all-zero (or empty) input is returned unchanged.
    """
    if bound <= 0.0:
        raise ValueError("bound must be positive")
    w = weights.astype(float).copy()
    total = float(w.sum())
    n = len(w)
    if n == 0 or total <= 0.0:
        return w
    if bound * n < total:  # cannot keep all <= bound at this total -> equal is the closest
        return pd.Series(total / n, index=w.index)
    for _ in range(1000):
        over = w > bound + 1e-12
        if not over.any():
            break
        excess = float((w[over] - bound).sum())
        w[over] = bound
        under_idx = w.index[w < bound - 1e-12]
        if len(under_idx) == 0:
            break
        w.loc[under_idx] = w.loc[under_idx] + excess / len(under_idx)
    return w


def vol_target(
    weights: pd.DataFrame,
    returns: pd.DataFrame,
    *,
    target_vol: float = 0.1,
    window: int = 63,
    periods_per_year: int = 252,
) -> pd.DataFrame:
    """Scale each date's weights so trailing realized portfolio vol tracks `target_vol`.

    Vol targeting stabilises a strategy's risk: when realized volatility runs hot the book
    is shrunk, when it is quiet the book is levered up, so the equity curve's vol stays near
    `target_vol` (annualized) instead of swinging with the regime. This is the lever that
    often decides whether a raw signal is investable.

    Strictly CAUSAL. The scale applied at date t is target_vol / realized_vol estimated from
    portfolio returns observed *before* t: the unscaled book's returns are formed with the
    prior day's weights, rolled into a `window`-day vol, annualized, and lagged one day. A
    return printed on day t therefore cannot move day t's position — only day t+1 onward.
    """
    cols = weights.columns
    r = returns.reindex(index=weights.index, columns=cols)

    # return of the unscaled target book: yesterday's weights earn today's return (causal)
    port_ret = (weights.shift(1) * r).sum(axis=1, min_count=1)
    realized = port_ret.rolling(window, min_periods=window).std(ddof=0)
    realized_ann = realized * np.sqrt(periods_per_year)

    # scale known at t uses vol through t-1 only (rolling estimate lagged a day)
    scale = (target_vol / realized_ann).shift(1)
    return weights.mul(scale, axis=0)


def risk_parity(cov: pd.DataFrame, *, max_iter: int = 1000, tol: float = 1e-12) -> pd.Series:
    """Equal-risk-contribution (risk-parity) long-only weights from a covariance matrix.

    Finds weights where every asset contributes the same share of portfolio variance,
    w_i·(Σw)_i equal across i. When assets are uncorrelated this reduces to inverse-vol
    weighting (the calmer name gets more capital); with correlation it also de-weights
    names that are redundant with the rest of the book. Solved by Spinu's cyclical
    coordinate descent — each pass updates one weight via the positive root of a scalar
    quadratic — which converges monotonically for a PSD matrix. Weights are positive and
    sum to 1. Names with a NaN row/column are dropped and returned as 0 weight.
    """
    clean = cov.dropna(axis=1, how="all").dropna(axis=0, how="all")
    names = clean.index.intersection(clean.columns)
    sigma = clean.loc[names, names].to_numpy(dtype=float)
    n = sigma.shape[0]
    if n == 0:
        return pd.Series(0.0, index=cov.index)

    x = 1.0 / np.sqrt(np.diag(sigma))  # inverse-vol warm start
    for _ in range(max_iter):
        x_prev = x.copy()
        for i in range(n):
            a = sigma[i, i]
            b = float(sigma[i, :] @ x) - a * x[i]  # sum_{j != i} sigma_ij x_j
            x[i] = (-b + np.sqrt(b * b + 4.0 * a)) / (2.0 * a)  # positive root, RC_i = 1
        if np.abs(x - x_prev).max() < tol:
            break

    weights = pd.Series(x / x.sum(), index=names)
    return weights.reindex(cov.index).fillna(0.0)


def risk_contributions(weights: pd.Series, cov: pd.DataFrame) -> pd.Series:
    """Percent contribution of each position to total portfolio variance (sums to 1).

    The central-risk decomposition — which positions actually drive the book's risk. The risk
    contribution of asset i is ``w_i · (Σw)_i``; normalized by the portfolio variance ``wᵀΣw``
    it gives the share each name contributes, and the shares sum to 1. A risk-parity book has
    equal contributions by construction; a concentrated or high-vol position shows up as a
    large share. ``weights`` is aligned to ``cov``'s columns by label (missing → 0); a
    zero-variance (degenerate) book returns all zeros rather than dividing by zero.

    The shares are a convex partition (each in ``[0, 1]``) only for a same-sign (e.g. long-only)
    book. For a long/short book a marginal contribution can be negative and individual shares
    can fall outside ``[0, 1]`` — they still sum to 1, but the "share of risk" reading no longer
    holds, since a hedge leg can *reduce* total variance.
    """
    cols = cov.columns
    w = weights.reindex(cols).fillna(0.0).to_numpy(dtype=float)
    sigma = cov.to_numpy(dtype=float)
    portfolio_var = float(w @ sigma @ w)
    if portfolio_var <= 0.0:
        return pd.Series(0.0, index=cols)
    contrib = w * (sigma @ w)  # risk contribution per asset (sums to the portfolio variance)
    return pd.Series(contrib / portfolio_var, index=cols)


def effective_number_of_bets(weights: pd.Series, cov: pd.DataFrame) -> float:
    """Effective number of independent risk bets = ``1 / Σ (risk_contribution_i)²``.

    The inverse-Herfindahl of the risk contributions: a perfectly risk-balanced N-asset book
    scores ~N, a book whose risk is concentrated in one position scores ~1. This is
    'diversification is the product' as a single number — how many genuinely independent bets
    the book is really making. A degenerate (zero-variance) book scores 0.

    The ``1..N`` reading assumes a same-sign (e.g. long-only) book, where the risk
    contributions form a convex partition. For a long/short book the squared contributions can
    sum to more than 1 (negative shares squared still add), so the score can dip below 1 —
    a signal that hedging has made the book's risk *less*, not more, independent.
    """
    rc = risk_contributions(weights, cov)
    denom = float((rc**2).sum())
    return 1.0 / denom if denom > 0.0 else 0.0


def diversification_ratio(weights: pd.Series, cov: pd.DataFrame) -> float:
    """Weighted-average standalone vol / portfolio vol (>= 1; higher = more diversification).

    When the names are uncorrelated the portfolio vol falls well below the weighted average of
    the standalone vols, so the ratio is large; for perfectly correlated names it collapses to
    1 (no diversification benefit). Choueifaty-Coignard's 'most-diversified portfolio' is the
    one that maximizes this. ``weights`` is aligned to ``cov`` by label; a zero-vol book → 0.
    """
    cols = cov.columns
    w = weights.reindex(cols).fillna(0.0).to_numpy(dtype=float)
    sigma = cov.to_numpy(dtype=float)
    weighted_avg_vol = float(np.abs(w) @ np.sqrt(np.diag(sigma)))
    port_vol = float(np.sqrt(max(w @ sigma @ w, 0.0)))
    return weighted_avg_vol / port_vol if port_vol > 0.0 else 0.0


def mean_variance(
    expected_returns: pd.Series, cov: pd.DataFrame, *, gross: float = 1.0
) -> pd.Series:
    """Analytic max-Sharpe (tangency) weights w ∝ Σ⁻¹ μ, normalized to `gross`.

    Solves the unconstrained mean-variance problem with a plain `np.linalg.solve` (no
    cvxpy): the direction Σ⁻¹μ is the maximum-Sharpe portfolio. Weights are then scaled
    so their gross exposure (sum of absolute values, L1) equals `gross` — this admits
    short legs when an expected return is negative. Names with a NaN forecast are dropped
    and returned as 0 weight; the result is reindexed to `expected_returns`'s index.
    """
    valid = expected_returns.dropna().index.intersection(cov.columns)
    mu = expected_returns.reindex(valid).to_numpy(dtype=float)
    sigma = cov.loc[valid, valid].to_numpy(dtype=float)

    raw = np.linalg.solve(sigma, mu)
    l1 = float(np.abs(raw).sum())
    scaled = gross * raw / l1 if l1 > 0.0 else np.zeros_like(raw)

    weights = pd.Series(scaled, index=valid)
    return weights.reindex(expected_returns.index).fillna(0.0)
