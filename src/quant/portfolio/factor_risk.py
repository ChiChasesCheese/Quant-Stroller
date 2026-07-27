"""Factor / beta neutralization — keep the idiosyncratic, hedge out the broad factor.

Citadel's portfolio-construction goal is to maximize *idiosyncratic* (stock-selection)
return while neutralizing broad systematic factor exposure — market beta, size, momentum
— typically hedged via an index/ETF/futures overlay. These helpers do the return-stream
version of that: estimate a stream's trailing beta to a factor and subtract the
factor-mimicking component, leaving the residual (idiosyncratic) return.

Both are strictly CAUSAL: the beta used on day t is estimated from a trailing window
through t-1 (lagged one day), so a factor move on day t cannot retroactively change the
hedge applied to day t. Inputs are plain return Series sharing a Date index.

Construction-side counterparts: :func:`factor_neutralize` projects a weight book to *zero*
net factor exposure (``B'w = 0``), while :func:`factor_budget_cap` /:func:`factor_budget`
only *cap* the exposures at a per-factor budget (``|B'w| <= c``) — keep a bounded,
intentional tilt instead of zeroing it (Grinold-Kahn / Barra active-risk control).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from quant.core.market_structure import ConstructFn


@dataclass
class FactorExposure:
    """A return stream's risk decomposed into multi-factor exposures + the idiosyncratic part.

    ``betas`` are the regression loadings (one per factor); ``alpha`` is the intercept (the
    average return unexplained by the factors); ``r_squared`` is the systematic fraction of
    variance; ``idio_vol`` is the residual (stock-selection) volatility and ``total_vol`` the
    stream's own volatility — Citadel maximizes idiosyncratic risk, so ``idio_vol`` relative
    to ``total_vol`` (and a low ``r_squared``) is the goal.
    """

    betas: pd.Series
    alpha: float
    r_squared: float
    idio_vol: float
    total_vol: float

    def summary(self) -> dict[str, Any]:
        return {
            "betas": self.betas.to_dict(),
            "alpha": self.alpha,
            "r_squared": self.r_squared,
            "idio_vol": self.idio_vol,
            "total_vol": self.total_vol,
        }


def factor_exposures(returns: pd.Series, factors: pd.DataFrame) -> FactorExposure:
    """Decompose a return stream's risk into multi-factor exposures + idiosyncratic residual.

    Runs an OLS regression of ``returns`` on the ``factors`` panel (with an intercept) and
    reports the factor loadings (betas), the intercept (alpha), the systematic fraction R^2,
    and the idiosyncratic vs total volatility. This is the central-risk view Citadel runs over
    every pod — how much of the book's risk is explained by market / size / momentum / value /
    quality factors vs genuine stock selection. A pure cross-sectional diagnostic over the
    rows it is given (pass a trailing slice to keep a backtest causal); NaNs are dropped pairwise.
    """
    aligned = pd.concat([returns.rename("_y"), factors], axis=1).dropna()
    y = aligned["_y"].to_numpy(dtype=float)
    f = aligned.drop(columns="_y")
    x = np.column_stack([np.ones(len(f)), f.to_numpy(dtype=float)])  # intercept + factors
    coef, *_ = np.linalg.lstsq(x, y, rcond=None)
    fitted = x @ coef
    residual = y - fitted
    ss_res = float(residual @ residual)
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r_squared = 1.0 - ss_res / ss_tot if ss_tot > 0.0 else 0.0
    # in-sample OLS with an intercept has R^2 in [0, 1]; clamp away float-noise excursions
    # (a near-constant return stream makes ss_tot ~ 1e-35 and the ratio blow past the bounds).
    r_squared = min(max(r_squared, 0.0), 1.0)
    return FactorExposure(
        betas=pd.Series(coef[1:], index=f.columns),
        alpha=float(coef[0]),
        r_squared=float(r_squared),
        idio_vol=float(residual.std(ddof=0)),
        total_vol=float(y.std()),
    )


def rolling_beta(returns: pd.Series, factor: pd.Series, *, window: int) -> pd.Series:
    """Causal trailing beta of ``returns`` on ``factor`` (``Cov / Var`` over ``window``).

    The beta dated t is estimated from the ``window`` observations ending at t and then
    lagged one day, so it is knowable before day t's returns print. A window with zero
    factor variance yields NaN (no identifiable beta) rather than a divide-by-zero."""
    f = factor.reindex(returns.index)
    cov = returns.rolling(window, min_periods=window).cov(f)
    var = f.rolling(window, min_periods=window).var()
    beta = cov / var.replace(0.0, np.nan)
    return beta.shift(1)


def beta_hedge(returns: pd.Series, factor: pd.Series, *, window: int) -> pd.Series:
    """The factor-neutralized (residual) return stream: ``returns - beta_{t-1} * factor_t``.

    Subtracts the part of each day's return explained by the factor at the stream's own
    trailing beta — the return-stream analog of overlaying a short index/futures hedge
    sized to the book's beta. The result has a net factor exposure near zero, isolating
    the idiosyncratic return. Causal (the beta is lagged one day)."""
    f = factor.reindex(returns.index)
    return returns - rolling_beta(returns, factor, window=window) * f


@dataclass(frozen=True)
class FactorRiskModel:
    """A fitted structured risk model: asset factor ``loadings`` (B), the ``factor_cov`` (Sigma_F),
    and per-asset ``specific_var`` (the diagonal D). ``covariance()`` assembles the Barra-style
    ``Sigma = B Sigma_F B' + D`` (identical to :func:`quant.portfolio.covariance.factor_model_covariance`)."""

    loadings: pd.DataFrame  # N x K
    factor_cov: pd.DataFrame  # K x K
    specific_var: pd.Series  # N

    def covariance(self) -> pd.DataFrame:
        names = self.loadings.index
        factors = self.loadings.columns
        b = self.loadings.to_numpy(dtype=float)
        # align the model's fields to the loadings by label (not position)
        fcov = self.factor_cov.reindex(index=factors, columns=factors).to_numpy(dtype=float)
        spec = self.specific_var.reindex(names).to_numpy(dtype=float)
        sigma = b @ fcov @ b.T + np.diag(spec)
        return pd.DataFrame(sigma, index=names, columns=names)


def fit_factor_risk_model(
    asset_returns: pd.DataFrame, factor_returns: pd.DataFrame
) -> FactorRiskModel:
    """Fit a :class:`FactorRiskModel` by regressing each asset on the factors (OLS with an
    intercept): the slopes are the loadings, the residual variance is the specific risk, and the
    sample factor covariance is ``Sigma_F``. Rows with NaNs are dropped via an inner date join.
    Asset and factor column names must be disjoint (a tradable can't be its own factor)."""
    shared = asset_returns.columns.intersection(factor_returns.columns)
    if len(shared):
        raise ValueError(f"asset and factor columns must be disjoint; shared: {list(shared)}")
    aligned = pd.concat([asset_returns, factor_returns], axis=1, join="inner").dropna()
    a = aligned[asset_returns.columns].to_numpy(dtype=float)
    f = aligned[factor_returns.columns].to_numpy(dtype=float)
    t, k = f.shape
    x = np.column_stack([np.ones(t), f])
    coef, *_ = np.linalg.lstsq(x, a, rcond=None)
    resid = a - x @ coef
    dof = max(t - (k + 1), 1)
    return FactorRiskModel(
        loadings=pd.DataFrame(
            coef[1:].T, index=asset_returns.columns, columns=factor_returns.columns
        ),
        factor_cov=pd.DataFrame(
            np.atleast_2d(np.cov(f, rowvar=False, ddof=1)),
            index=factor_returns.columns,
            columns=factor_returns.columns,
        ),
        specific_var=pd.Series((resid**2).sum(axis=0) / dof, index=asset_returns.columns),
    )


@dataclass(frozen=True)
class FactorRiskDecomposition:
    """A book's variance split into systematic (per-factor) and idiosyncratic risk.

    ``total_variance = factor_variance + specific_variance``; ``factor_fraction`` is the systematic
    share; ``factor_contributions`` decomposes ``factor_variance`` across the factors (sums to it)."""

    total_variance: float
    factor_variance: float
    specific_variance: float
    factor_fraction: float
    factor_contributions: pd.Series


def factor_risk_decomposition(
    weights: pd.Series, model: FactorRiskModel
) -> FactorRiskDecomposition:
    """Attribute a book's variance to factors vs stock selection (the central-risk view).

    The book's factor exposure is ``B' w``; its systematic variance is the quadratic form through
    ``Sigma_F`` (decomposed per factor by the marginal contributions ``exposure_i · (Sigma_F·exposure)_i``),
    and its specific variance is ``Σ_i w_i² · specific_var_i``. ``weights`` is aligned to the model's
    assets by label (missing → 0). A factor-neutral book (``B' w = 0``) carries ~zero factor risk."""
    names = model.loadings.index
    factors = model.loadings.columns
    w = weights.reindex(names).fillna(0.0).to_numpy(dtype=float)
    b = model.loadings.to_numpy(dtype=float)
    # align the model's fields to the loadings by label (not position)
    fcov = model.factor_cov.reindex(index=factors, columns=factors).to_numpy(dtype=float)
    exposure = b.T @ w  # K factor exposures
    weighted = fcov @ exposure
    per_factor = exposure * weighted  # marginal factor contributions (sum to factor variance)
    factor_var = float(exposure @ weighted)
    specific_var = float((w**2) @ model.specific_var.reindex(names).to_numpy(dtype=float))
    total = factor_var + specific_var
    return FactorRiskDecomposition(
        total_variance=total,
        factor_variance=factor_var,
        specific_variance=specific_var,
        factor_fraction=factor_var / total if total > 0.0 else 0.0,
        factor_contributions=pd.Series(per_factor, index=factors),
    )


def factor_neutralize(weights: pd.Series, loadings: pd.DataFrame) -> pd.Series:
    """Project a book orthogonal to every factor loading at once — zero net factor exposure.

    Returns ``w - B (B'B)^-1 B' w``, the part of ``weights`` orthogonal to the column space of the
    ``loadings`` ``B`` (assets x factors), so ``B' w_neutral = 0`` for *every* factor at once. This
    is the construction counterpart to :func:`factor_risk_decomposition` (which measures factor
    risk) and the multi-factor, simultaneous version of ``alpha.features.neutralize`` (one factor,
    sequential — which leaves residual exposure when factors are correlated). ``weights`` is aligned
    to ``loadings`` by label (missing → 0); a singular ``B'B`` (collinear factors) falls back to the
    pseudo-inverse, so neutralization never blows up."""
    w = weights.reindex(loadings.index).fillna(0.0).to_numpy(dtype=float)
    b = loadings.to_numpy(dtype=float)
    projection = b @ np.linalg.pinv(b.T @ b) @ (b.T @ w)
    return pd.Series(w - projection, index=loadings.index)


def _budget_vector(budget: Mapping[str, float] | float, factors: pd.Index) -> np.ndarray:
    """Broadcast/validate a budget spec into a per-factor cap vector (``inf`` = uncapped)."""
    if isinstance(budget, Mapping):
        unknown = set(budget) - set(factors)
        if unknown:
            raise ValueError(f"budget names unknown factors: {sorted(unknown)}")
        caps = np.array([float(budget.get(str(f), np.inf)) for f in factors], dtype=float)
    else:
        caps = np.full(len(factors), float(budget))
    if np.isnan(caps).any() or (caps < 0.0).any():
        raise ValueError("budget caps must be >= 0")
    return caps


def factor_budget_cap(
    weights: pd.Series,
    loadings: pd.DataFrame,
    budget: Mapping[str, float] | float,
    *,
    demean: bool = False,
    tol: float = 1e-12,
    max_iter: int = 100_000,
) -> pd.Series:
    """Cap a book's factor exposures at a *budget* (bounded, not fully neutralized).

    Projects ``weights`` onto the convex box ``{w : |B'w| <= c}`` — the minimal-L2
    adjustment that brings every factor exposure inside its budget, keeping the bounded,
    *intentional* part of the tilt instead of zeroing it (Grinold-Kahn / Barra-style
    active-risk control; ``budget=0`` degenerates to :func:`factor_neutralize`).

    Uses Dykstra's alternating-projection algorithm over the per-factor slabs: for a
    violated factor ``j`` with loading column ``b_j``, the exact projection onto
    ``{w : b_j'w <= c_j}`` is ``w - ((b_j'w - c_j) / ||b_j||^2) * b_j`` (analogous for
    the lower bound); Dykstra's correction terms make the cycle converge to the *exact*
    L2 projection onto the intersection (the set is convex, nonempty — it contains the
    fully neutralized book). Dependency-free (numpy only).

    ``weights`` is aligned to ``loadings`` by label (missing → 0). ``budget`` is either a
    scalar (broadcast to all factors) or a ``{factor: cap}`` mapping (missing factors are
    left uncapped; unknown names raise). A zero-norm loading column constrains nothing and
    is skipped. Purely cross-sectional — causal as long as ``loadings`` are estimated from
    data through t-1 (same convention as :func:`factor_neutralize`).

    **Dollar exposure.** Each projection step moves the book along ``b_j``, so ``sum(w)``
    shifts by ``-lambda * sum(b_j)`` — a book that went in dollar-neutral comes out with a
    net long/short tilt unless every loading column sums to zero *over the names being
    projected*. Exposures standardized on the full cross-section and then reindexed to a
    held subset do NOT satisfy that (the subset mean is not the universe mean), which is
    how a "beta-capped" sleeve silently acquires net exposure. ``demean=True`` subtracts
    each column's mean over ``loadings.index`` first, i.e. projects inside the subspace
    orthogonal to ``1`` — the box analogue of ``factor_neutralize(add_intercept=True)``.
    For a dollar-neutral book this caps the *identical* exposure (``b'w == (b - mean)'w``
    when ``sum(w) == 0``); for a net-long book it caps the demeaned exposure instead, so
    it is opt-in rather than the default."""
    caps = _budget_vector(budget, loadings.columns)
    if demean:
        loadings = loadings - loadings.mean()
    w = weights.reindex(loadings.index).fillna(0.0).to_numpy(dtype=float)
    b = loadings.to_numpy(dtype=float)
    norms2 = (b**2).sum(axis=0)
    active = [j for j in range(b.shape[1]) if np.isfinite(caps[j]) and norms2[j] > 0.0]
    x = w.copy()
    corrections = np.zeros((len(active), len(w)))
    for _ in range(max_iter):
        x_prev = x.copy()
        for i, j in enumerate(active):
            y = x + corrections[i]
            exposure = float(b[:, j] @ y)
            if exposure > caps[j]:
                x = y - ((exposure - caps[j]) / norms2[j]) * b[:, j]
            elif exposure < -caps[j]:
                x = y - ((exposure + caps[j]) / norms2[j]) * b[:, j]
            else:
                x = y
            corrections[i] = y - x
        if float(np.max(np.abs(x - x_prev), initial=0.0)) <= tol:
            break
    return pd.Series(x, index=loadings.index)


def factor_budget(
    loadings: pd.DataFrame, budget: Mapping[str, float] | float, *, demean: bool = False
) -> ConstructFn:
    """A ``construct=`` hook that caps a weight book's factor exposures at a budget, per date.

    The returned ``(weights, bundle) -> weights`` applies :func:`factor_budget_cap` to each
    date's cross-section, so the book's exposure series stays inside ``[-c, +c]`` for every
    factor on every date. Loadings are restricted to the names actually in the weight panel
    (names without loadings pass through untouched — implicitly zero-loading, so the minimal
    adjustment never moves them); NaN weights are treated as 0. Causal by the same
    convention as :func:`quant.risk.neutralize.factor_neutralize`: the transform acts
    strictly within a single date, and ``loadings`` must be estimated from data through
    t-1 (the truncation-invariance gate would catch any leak).

    ``demean=True`` is forwarded to :func:`factor_budget_cap` and matters here in particular:
    the hook restricts ``loadings`` to the names present in the weight panel, so a column
    standardized over a wider universe is not zero-mean on that restriction and the
    projection would drift ``sum(w)``."""
    caps_check = _budget_vector(budget, loadings.columns)  # fail fast on a bad budget spec
    del caps_check

    def construct(weights: pd.DataFrame, bundle: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
        sub = loadings.reindex(weights.columns).dropna(how="any")
        out = weights.fillna(0.0)
        if sub.empty:
            return out
        held = list(sub.index)
        for ts in out.index:
            capped = factor_budget_cap(out.loc[ts, held], sub, budget, demean=demean)
            out.loc[ts, held] = capped.to_numpy(dtype=float)
        return out

    return construct
