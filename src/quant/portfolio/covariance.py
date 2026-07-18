"""Covariance / market-risk estimators for portfolio construction.

Inputs are (dates x tickers) return panels; outputs are (tickers x tickers) covariance
matrices or scalar portfolio volatilities. Estimators are pure and use only the rows
they are given — pass a trailing slice to keep a backtest causal.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def sample_cov(returns: pd.DataFrame, *, window: int | None = None) -> pd.DataFrame:
    """Sample covariance of asset returns (ddof=1).

    Full-sample by default; pass `window` to use only the most recent `window` rows
    (a trailing estimate — keep it causal by slicing the panel up to the as-of date).
    NaNs are handled pairwise (pandas `.cov()`), so partially-missing names still
    contribute every complete pair.
    """
    panel = returns if window is None else returns.tail(window)
    return panel.cov()


def ledoit_wolf_cov(returns: pd.DataFrame) -> pd.DataFrame:
    """Ledoit-Wolf (2003) shrinkage covariance toward a constant-correlation target.

    The sample covariance is a noisy, often ill-conditioned estimator when the number of
    names approaches the number of observations; its extreme eigenvalues are biased and it
    inverts badly inside an optimizer. This shrinks it toward a structured target F that
    keeps the sample variances but replaces every pairwise correlation with the *average*
    sample correlation:

        Sigma_hat = delta*F + (1 - delta)*S

    delta in [0, 1] is not a hyperparameter — it is the analytically optimal intensity
    that minimises expected Frobenius loss, estimated from the data via Ledoit & Wolf's
    pi (sampling variance of S), rho (covariance of S with F) and gamma (target
    misspecification): delta* = ((pi - rho) / gamma) / T, clipped to [0, 1]. Noisier
    samples (small T, near-singular S) get pulled harder toward F; a clean, large sample
    is barely touched. The result is symmetric PSD by construction (a convex blend of two
    PSD matrices).

    NaNs are dropped gracefully: all-NaN names are removed, then rows with any remaining
    NaN are dropped listwise so S stays PSD. Result is indexed by the surviving names.
    """
    clean = returns.dropna(axis=1, how="all").dropna(axis=0, how="any")
    cols = clean.columns
    x = clean.to_numpy(dtype=float)
    t, n = x.shape
    if t < 2 or n == 0:
        return clean.cov()

    y = x - x.mean(axis=0)  # demeaned
    s = (y.T @ y) / t  # sample cov, MLE (1/T) convention
    var = np.diag(s)
    std = np.sqrt(var)

    if n == 1:
        return pd.DataFrame(s, index=cols, columns=cols)

    outer = np.outer(std, std)
    safe = np.where(outer == 0.0, np.nan, outer)
    corr = s / safe
    off = ~np.eye(n, dtype=bool)
    r_bar = float(np.nanmean(corr[off]))

    # constant-correlation target: keep variances, average the correlations
    f = r_bar * outer
    np.fill_diagonal(f, var)

    # pi: summed sampling variance of the sample-covariance entries
    y2 = y**2
    pi_mat = (y2.T @ y2) / t - s**2
    pi = float(pi_mat.sum())

    # rho: covariance between S and target F (diagonal + constant-corr off-diagonal terms)
    rho_diag = float(np.trace(pi_mat))
    b = (y2 - var) * y  # column i: (y_ti^2 - s_ii) * y_ti
    theta = (b.T @ y) / t  # theta[i, j] = θ_{ii,ij}
    weight = np.outer(1.0 / std, std)  # std[j] / std[i]
    rho_off = r_bar * float((weight * theta)[off].sum())
    rho = rho_diag + rho_off

    # gamma: target misspecification (Frobenius distance F - S; diagonal cancels)
    gamma = float(((f - s) ** 2).sum())

    if gamma <= 0.0:
        delta = 0.0
    else:
        kappa = (pi - rho) / gamma
        delta = float(min(1.0, max(0.0, kappa / t)))

    # δ is estimated with the 1/T (MLE) convention; rescale the returned blend to the
    # 1/(T-1) convention so it sits on the same scale as `sample_cov` and is swappable.
    sigma = (delta * f + (1.0 - delta) * s) * (t / (t - 1.0))
    return pd.DataFrame(sigma, index=cols, columns=cols)


def factor_model_covariance(
    asset_returns: pd.DataFrame, factor_returns: pd.DataFrame
) -> pd.DataFrame:
    """Structured (Barra/Axioma-style) factor-model covariance ``Sigma = B Sigma_F B' + D``.

    The third estimator next to :func:`sample_cov` and :func:`ledoit_wolf_cov`, and the one a
    central-risk desk runs: regress each asset on the ``factor_returns`` to get loadings ``B`` and
    a per-asset *specific* (idiosyncratic) variance, then rebuild the covariance as a low-rank
    factor part ``B Sigma_F B'`` plus a diagonal ``D`` of specific risk. Because it keeps only the
    diagonal of the residual covariance (the factors are assumed to explain all cross-asset
    co-movement), it is far better conditioned than the raw sample covariance when names approach
    observations — exactly the regime an optimizer inverts badly in. Returns a ``(names x names)``
    matrix; PSD by construction. Rows with NaNs are dropped pairwise via an inner date join."""
    shared = asset_returns.columns.intersection(factor_returns.columns)
    if len(shared):
        raise ValueError(f"asset and factor columns must be disjoint; shared: {list(shared)}")
    aligned = pd.concat([asset_returns, factor_returns], axis=1, join="inner").dropna()
    a = aligned[asset_returns.columns].to_numpy(dtype=float)  # T x N
    f = aligned[factor_returns.columns].to_numpy(dtype=float)  # T x K
    t, k = f.shape
    x = np.column_stack([np.ones(t), f])  # intercept + factors
    coef, *_ = np.linalg.lstsq(x, a, rcond=None)  # (K+1) x N
    loadings = coef[1:].T  # N x K
    resid = a - x @ coef
    dof = max(t - (k + 1), 1)
    specific_var = (resid**2).sum(axis=0) / dof  # N, the diagonal of D
    factor_cov = np.atleast_2d(np.cov(f, rowvar=False, ddof=1))  # K x K
    sigma = loadings @ factor_cov @ loadings.T + np.diag(specific_var)
    return pd.DataFrame(sigma, index=asset_returns.columns, columns=asset_returns.columns)


def mp_edges(n_obs: int, n_vars: int, *, sigma2: float = 1.0) -> tuple[float, float]:
    """Marchenko-Pastur bulk edges ``(λ_min, λ_max)`` for a Wishart ratio ``q = n_vars / n_obs``.

    For a sample correlation of ``n_vars`` series observed over ``n_obs`` rows (unit residual
    variance ``sigma2``), eigenvalues inside ``[λ_min, λ_max]`` are consistent with pure noise.
    Requires ``n_obs > 1`` and ``n_vars >= 1``.
    """
    if n_obs <= 1:
        raise ValueError(f"n_obs must be > 1 for MP edges, got {n_obs}")
    if n_vars < 1:
        raise ValueError(f"n_vars must be >= 1, got {n_vars}")
    if sigma2 < 0.0:
        raise ValueError(f"sigma2 must be >= 0, got {sigma2}")
    q = n_vars / n_obs
    sq = float(np.sqrt(q))
    return sigma2 * (1.0 - sq) ** 2, sigma2 * (1.0 + sq) ** 2


def rmt_denoise_cov(cov: pd.DataFrame, *, n_obs: int, method: str = "average_bulk") -> pd.DataFrame:
    """Clean a covariance via Marchenko-Pastur eigenvalue filtering on its correlation.

    Spikes above the MP upper edge are kept; eigenvalues in the bulk are replaced
    (``average_bulk``, default) by the mean of bulk eigenvalues so the correlation
    trace is preserved, then rescaled back to the original variances. This is
    **risk-model hygiene**, not an alpha signal — default call sites stay opt-in.

    Args:
        cov: symmetric ``(names x names)`` covariance.
        n_obs: number of return rows used to form ``cov`` (sets ``q = N / T``).
        method: ``"average_bulk"`` only for now (clip variants deferred).
    """
    if method != "average_bulk":
        raise ValueError(f"method must be 'average_bulk', got {method!r}")
    if n_obs <= 1:
        raise ValueError(f"n_obs must be > 1, got {n_obs}")
    cols = list(cov.columns)
    if list(cov.index) != cols:
        raise ValueError("cov must be square with identical index/columns")
    sigma = cov.to_numpy(dtype=float)
    n = sigma.shape[0]
    if n == 0:
        return cov.copy()
    var = np.clip(np.diag(sigma), 1e-18, None)
    std = np.sqrt(var)
    outer = np.outer(std, std)
    corr = sigma / outer
    # numerical symmetry
    corr = 0.5 * (corr + corr.T)
    evals, evecs = np.linalg.eigh(corr)
    # Estimate residual variance from the MP bulk (spikes inflate σ²=1).
    sigma2 = 1.0
    bulk_mask = np.ones(n, dtype=bool)
    for _ in range(5):
        _, lam_max = mp_edges(n_obs=n_obs, n_vars=n, sigma2=sigma2)
        bulk_mask = evals <= lam_max + 1e-12
        if not bulk_mask.any():
            break
        sigma2 = float(evals[bulk_mask].mean())
        if sigma2 <= 0.0:
            sigma2 = 1e-12
    cleaned_evals = evals.copy()
    if bulk_mask.any() and not bulk_mask.all():
        cleaned_evals[bulk_mask] = float(evals[bulk_mask].mean())
    elif bulk_mask.all():
        # no detectable spike — flatten everything to equal share of trace
        cleaned_evals[:] = float(evals.mean())
    # reconstruct correlation, then renormalize to unit diagonal (surgery breaks diag=1)
    corr_clean = evecs @ np.diag(cleaned_evals) @ evecs.T
    corr_clean = 0.5 * (corr_clean + corr_clean.T)
    diag = np.sqrt(np.clip(np.diag(corr_clean), 1e-18, None))
    corr_clean = corr_clean / np.outer(diag, diag)
    cleaned = corr_clean * outer
    return pd.DataFrame(cleaned, index=cols, columns=cols)


def portfolio_vol(weights: pd.Series, cov: pd.DataFrame, *, periods_per_year: int = 1) -> float:
    """Portfolio volatility sqrt(wᵀ Σ w), optionally annualized.

    `weights` is aligned to `cov`'s columns by label (missing names -> 0), so callers
    never rely on positional order. Pass `periods_per_year` (e.g. 252) to annualize a
    per-period covariance; the default of 1 returns the raw single-period sigma. The
    quadratic form is floored at 0 before the square root to absorb tiny negative
    round-off from a near-singular matrix.
    """
    w = weights.reindex(cov.columns).fillna(0.0).to_numpy(dtype=float)
    sigma = cov.to_numpy(dtype=float)
    var = float(w @ sigma @ w)
    return float(np.sqrt(max(var, 0.0) * periods_per_year))
