"""Random-matrix-theory (Marchenko-Pastur) denoising of correlation / covariance matrices.

Isolated spike for scout ticket **qs-i14g**. Nothing here is wired into ``src/quant``:
no ``Factor`` / ``Strategy`` / ``DataSource`` registration, no ledger, no verdict.

The claim under test (NOT tested here — see the README)
------------------------------------------------------
A sample correlation matrix built from ``T`` observations of ``N`` assets has, under the
null of independent assets, an eigenvalue spectrum that converges to the Marchenko-Pastur
(MP) law with aspect ratio ``q = N / T``. Eigenvalues inside the MP bulk therefore carry
*no* information about the population correlation: they are the fingerprint of estimation
noise. Replacing them with their common average ("eigenvalue clipping", Laloux et al. 1999)
leaves the signal eigenpairs alone, preserves the trace, and yields a better-conditioned,
better-behaved covariance for portfolio construction.

What this module is
-------------------
The estimator plus the closed forms needed to check it. Everything is a pure function of
the rows it is handed, so a trailing slice keeps a backtest causal — the same discipline
``quant.portfolio.covariance`` states for its own estimators.

Definitions used throughout (all standard):

* MP density on ``[l_minus, l_plus]``,  ``l_pm = sigma2 * (1 +/- sqrt(q)) ** 2``::

      rho(x) = sqrt((l_plus - x) * (x - l_minus)) / (2 * pi * q * sigma2 * x)

* Its first two moments are ``E[x] = sigma2`` and ``Var[x] = q * sigma2 ** 2``.
* "Clipping" maps every eigenvalue ``lambda_i <= l_plus`` to the average of that group,
  so ``sum(lambda)`` — i.e. ``trace`` — is preserved exactly.
* ``sigma2`` may be *fitted* rather than assumed 1: with ``k`` eigenvalues above the bulk
  holding a share ``s = sum_{i<k} lambda_i / N`` of the trace, the residual variance the
  bulk has to explain is ``sigma2 = (1 - s) / (1 - k / N)`` (Laloux's residual rule). The
  fixed point of that rule with the bulk edge it implies is found by iteration.

Known limitations (pinned by tests, not hidden)
-----------------------------------------------
* The residual rule leaks. One dominant market factor pulls so much trace mass out of the
  bulk that the fitted edge drops below 1, so eigenvalues just above 1 — noise by any
  reading — are retained as "signal". ``n_signal`` is therefore an upper bound on the
  factor count, not an estimate of it. See
  ``tests/scout_labs/rmt_denoise/test_rmt.py::test_residual_rule_leaks_eigenvalues_just_above_one_synthetic_only``.
* The claim lives in **correlation** space. Marginal volatilities are passed through
  untouched; RMT says nothing about them, so a covariance-space Frobenius comparison mostly
  measures vol sampling error and can flip sign.
* Nothing here handles missing data, PIT membership or survivorship. A real evaluation must
  feed it a PIT panel (``ohlcv_panels("us.stock")`` / ``sp500_close_panel``), never a
  today's-constituents backfill.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import pandas as pd

__all__ = [
    "DenoisedSpectrum",
    "denoise_correlation",
    "denoise_covariance",
    "fit_bulk_variance",
    "mp_bulk_edges",
    "mp_density",
]

_F = npt.NDArray[np.float64]


def mp_bulk_edges(q: float, sigma2: float = 1.0) -> tuple[float, float]:
    """Marchenko-Pastur bulk edges ``(l_minus, l_plus)`` for aspect ratio ``q = N / T``.

    ``q`` must be positive; ``q > 1`` (more assets than observations) is allowed and puts
    ``l_minus`` at a positive value while the sample matrix is singular — the caller is
    responsible for knowing that the ``N - T`` exact zeros are not MP bulk mass.
    """
    if not q > 0.0:
        raise ValueError(f"q must be positive, got {q}")
    if not sigma2 > 0.0:
        raise ValueError(f"sigma2 must be positive, got {sigma2}")
    root = float(np.sqrt(q))
    return sigma2 * (1.0 - root) ** 2, sigma2 * (1.0 + root) ** 2


def mp_density(x: _F | float, q: float, sigma2: float = 1.0) -> _F:
    """Marchenko-Pastur probability density, zero outside ``[l_minus, l_plus]``.

    This is the density of the *bulk* only. For ``q > 1`` the law also carries an atom of
    mass ``1 - 1 / q`` at zero, which a density cannot represent; that atom is excluded
    here, so the returned density integrates to ``min(1, 1 / q)``.
    """
    lo, hi = mp_bulk_edges(q, sigma2)
    xs = np.atleast_1d(np.asarray(x, dtype=float))
    out = np.zeros_like(xs)
    inside = (xs > lo) & (xs < hi)
    inner = xs[inside]
    out[inside] = np.sqrt((hi - inner) * (inner - lo)) / (2.0 * np.pi * q * sigma2 * inner)
    return out


@dataclass(frozen=True)
class DenoisedSpectrum:
    """Result of a denoising pass — the numbers a gate would want to read.

    Attributes:
        eigenvalues: the *original* sample eigenvalues, descending.
        denoised_eigenvalues: eigenvalues after clipping, descending.
        n_signal: how many eigenvalues sat strictly above the fitted bulk edge.
        bulk_edge: the fitted ``l_plus``.
        sigma2: the fitted bulk variance.
        q: aspect ratio ``N / T`` used.
    """

    eigenvalues: _F
    denoised_eigenvalues: _F
    n_signal: int
    bulk_edge: float
    sigma2: float
    q: float


def fit_bulk_variance(
    eigenvalues: _F, q: float, *, max_iter: int = 100, tol: float = 1e-12
) -> tuple[float, int]:
    """Fit ``sigma2`` and the signal count ``k`` by Laloux's residual rule, iterated.

    Start from ``sigma2 = 1`` (eigenvalues of a *correlation* matrix average to 1), count
    how many eigenvalues sit above the implied edge, recompute the variance the remaining
    ones have to carry, repeat until ``k`` stops moving. Returns ``(sigma2, k)``.

    The iteration is monotone in practice but is capped anyway; it terminates on a repeated
    ``k``, which is the only thing that can cycle (``sigma2`` is a function of ``k``).
    """
    lam = np.sort(np.asarray(eigenvalues, dtype=float))[::-1]
    n = lam.size
    if n == 0:
        raise ValueError("eigenvalues is empty")
    sigma2 = 1.0
    k = 0
    for _ in range(max_iter):
        _, hi = mp_bulk_edges(q, sigma2)
        k_new = int(np.sum(lam > hi))
        # every eigenvalue above the bulk would leave nothing for the bulk to explain
        k_new = min(k_new, n - 1)
        signal_share = float(lam[:k_new].sum()) / n
        denom = 1.0 - k_new / n
        sigma2_new = (1.0 - signal_share) / denom
        if not sigma2_new > 0.0:  # pathological input (negative eigenvalues)
            raise ValueError(
                "fitted bulk variance is non-positive — input is not a valid Gram matrix"
            )
        if k_new == k and abs(sigma2_new - sigma2) <= tol:
            return sigma2_new, k_new
        sigma2, k = sigma2_new, k_new
    return sigma2, k


def denoise_correlation(
    corr: _F, q: float, *, fit_sigma2: bool = True, sigma2: float = 1.0
) -> tuple[_F, DenoisedSpectrum]:
    """Clip the MP bulk of a correlation matrix; return ``(denoised_corr, spectrum)``.

    Args:
        corr: symmetric ``(N, N)`` correlation matrix (unit diagonal).
        q: aspect ratio ``N / T`` of the sample the matrix came from.
        fit_sigma2: fit the bulk variance with :func:`fit_bulk_variance` (default) instead
            of assuming ``sigma2``.
        sigma2: bulk variance used when ``fit_sigma2`` is False.

    The clipped matrix keeps the eigenvectors, keeps the trace, and is rescaled so its
    diagonal is exactly 1 again (clipping perturbs the diagonal by O(1/N)). It is positive
    semi-definite by construction: every returned eigenvalue is >= the clipped average,
    which is positive whenever the input has non-negative eigenvalues.
    """
    mat = np.asarray(corr, dtype=float)
    if mat.ndim != 2 or mat.shape[0] != mat.shape[1]:
        raise ValueError(f"corr must be square, got shape {mat.shape}")
    if mat.shape[0] < 2:
        raise ValueError("need at least 2 assets to denoise")
    if not np.allclose(mat, mat.T, atol=1e-10):
        raise ValueError("corr must be symmetric")

    vals, vecs = np.linalg.eigh(mat)
    order = np.argsort(vals)[::-1]
    vals, vecs = vals[order], vecs[:, order]

    fitted_sigma2, k = fit_bulk_variance(vals, q) if fit_sigma2 else (sigma2, None)  # type: ignore[assignment]
    _, hi = mp_bulk_edges(q, fitted_sigma2)
    if k is None:
        k = int(np.sum(vals > hi))
        k = min(k, vals.size - 1)

    clipped = vals.copy()
    if k < vals.size:
        clipped[k:] = float(vals[k:].mean())

    denoised = (vecs * clipped) @ vecs.T
    scale = np.sqrt(np.diag(denoised))
    denoised = denoised / np.outer(scale, scale)
    np.fill_diagonal(denoised, 1.0)
    denoised = 0.5 * (denoised + denoised.T)

    spectrum = DenoisedSpectrum(
        eigenvalues=vals,
        denoised_eigenvalues=clipped,
        n_signal=int(k),
        bulk_edge=float(hi),
        sigma2=float(fitted_sigma2),
        q=float(q),
    )
    return denoised, spectrum


def denoise_covariance(
    returns: pd.DataFrame, *, fit_sigma2: bool = True
) -> tuple[pd.DataFrame, DenoisedSpectrum]:
    """Denoise the covariance of a ``(dates x tickers)`` return panel.

    Correlations are denoised; the *marginal* volatilities are left alone (RMT says nothing
    about them) and re-applied, so ``diag`` of the result equals the sample variances
    exactly. Uses only the rows it is handed — pass a trailing slice to stay causal.

    Raises ``ValueError`` on NaNs (imputation is a decision the caller must make in the
    open), on a constant column (undefined correlation) and on fewer than 2 observations.
    """
    if returns.isna().to_numpy().any():
        raise ValueError("returns contains NaN — drop or fill upstream, never silently here")
    obs, n_assets = returns.shape
    if obs < 2 or n_assets < 2:
        raise ValueError(f"need >= 2 observations and >= 2 assets, got {returns.shape}")
    std = returns.std(ddof=1)
    if bool((std <= 0.0).any()):
        raise ValueError(
            f"constant column(s), correlation undefined: {list(std[std <= 0.0].index)}"
        )

    corr = returns.corr().to_numpy()
    denoised_corr, spectrum = denoise_correlation(corr, n_assets / obs, fit_sigma2=fit_sigma2)
    vol = std.to_numpy()
    cov = denoised_corr * np.outer(vol, vol)
    return pd.DataFrame(cov, index=returns.columns, columns=returns.columns), spectrum
