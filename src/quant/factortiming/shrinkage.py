"""The three-layer shrinkage of Lehnherr, Mehta & Nagel (2025).

The naive mean-variance weight ``w = Σ⁻¹ μ`` overfits catastrophically when the
number of (managed) portfolios approaches the sample length. The paper disciplines
it with three stacked shrinkages:

1. **Covariance shrinkage** — :func:`ledoit_wolf_identity`. Ledoit-Wolf toward a
   *scaled-identity* target (the average portfolio variance times ``I``), with the
   analytically-optimal intensity. Keeps ``Σ̂`` well-conditioned at KJ ≈ thousands.

2. **Weight shrinkage** — :func:`kns_weights`. The Kozak-Nagel-Santosh (2020)
   Bayesian/ridge penalty ``ŵ = (Σ̂ + (λ/T)·P)⁻¹ μ̂`` where the block-diagonal
   ``P`` penalises only the *timing* portfolios (the factor-predictor interactions),
   leaving the raw factors unpenalised. ``λ→∞`` collapses to the static
   mean-variance book (raw factors only); ``λ=0`` is the naive estimator. The
   penalty on each timing portfolio is proportional to its own variance.

3. **Factor rotation** — :func:`implied_factor_weights` / :func:`rescale_rotation`.
   The realised book is re-expressed as an implied *conditional* weight on each raw
   factor and rescaled so the gross weight across factors is exactly 1 every period
   — the strategy rotates between factors rather than levering the whole book.
"""

from __future__ import annotations

import numpy as np


def ledoit_wolf_identity(returns: np.ndarray) -> tuple[np.ndarray, float]:
    """Ledoit-Wolf (2004) shrinkage of the sample covariance toward a scaled identity.

    ``returns`` is a ``(T, N)`` array (rows = periods). Returns ``(Σ̂, δ)`` where
    ``Σ̂ = δ·μ·I + (1-δ)·S`` — ``S`` the sample covariance (MLE, ``1/T``), ``μ`` the
    mean of its diagonal (average variance), and ``δ ∈ [0, 1]`` the analytically
    optimal intensity that minimises expected Frobenius loss (noisier / higher-dim
    samples get pulled harder toward the target). Symmetric PSD by construction."""
    x = np.asarray(returns, dtype=float)
    t, n = x.shape
    if t < 2 or n == 0:
        raise ValueError("need at least 2 rows and 1 column")
    y = x - x.mean(axis=0)
    s = (y.T @ y) / t
    mu = float(np.trace(s) / n)
    target = mu * np.eye(n)

    d2 = float(np.sum((s - target) ** 2))  # ||S - μI||²_F
    # b̄² = (1/T²) Σ_t ||y_t y_tᵀ - S||²_F. Expanded to avoid materialising T dense nxn
    # outer products (prohibitive at n≈1500): ||y_t y_tᵀ||²=‖y_t‖⁴, ⟨y_t y_tᵀ,S⟩=y_tᵀS y_t.
    sq_norm = (y**2).sum(axis=1)  # ‖y_t‖² per period
    quad = np.einsum("ij,ij->i", y @ s, y)  # y_tᵀ S y_t per period
    s_fro2 = float(np.sum(s**2))
    b2bar = float((np.sum(sq_norm**2) - 2.0 * np.sum(quad) + t * s_fro2) / (t * t))
    b2 = min(b2bar, d2)
    delta = 0.0 if d2 <= 0.0 else b2 / d2
    delta = float(min(1.0, max(0.0, delta)))
    sigma = delta * target + (1.0 - delta) * s
    if t > 1:
        sigma = sigma * (t / (t - 1.0))  # to the unbiased (1/(T-1)) scale
    return sigma, delta


def kns_weights(
    mu: np.ndarray,
    cov: np.ndarray,
    *,
    lam: float,
    t: int,
    free_mask: np.ndarray,
) -> np.ndarray:
    """Kozak-Nagel-Santosh (2020) shrunk mean-variance weights.

    ``ŵ = (Σ̂ + (λ/T)·P)⁻¹ μ̂`` with ``P = diag(p)``: ``p_i = 0`` where
    ``free_mask[i]`` is True (the raw factors — left unpenalised), else
    ``p_i = Σ̂_ii`` (the timing portfolio's own variance). ``λ`` is the shrinkage
    strength, scaled by the training length ``t`` so smaller samples shrink harder.

    ``λ = 0`` reproduces the naive ``Σ̂⁻¹ μ̂``; ``λ → ∞`` drives every timing weight
    to zero, leaving only the raw-factor (static mean-variance) book."""
    mu = np.asarray(mu, dtype=float)
    cov = np.asarray(cov, dtype=float)
    free_mask = np.asarray(free_mask, dtype=bool)
    penalty = np.where(free_mask, 0.0, np.diag(cov))
    a = cov + (lam / float(t)) * np.diag(penalty)
    return np.linalg.solve(a, mu)


def implied_factor_weights(
    w: np.ndarray,
    predictor_row: np.ndarray,
    factor_index: np.ndarray,
    n_factors: int,
) -> np.ndarray:
    """Collapse KJ managed-portfolio weights into K implied per-factor weights at one date.

    The managed portfolio in column ``c`` contributes ``w[c] · predictor_row[c]`` to
    its parent raw factor ``factor_index[c]``; the implied weight on factor ``k`` is
    the sum of those contributions. ``predictor_row`` holds the (lagged, standardised)
    predictor value driving each managed column at that date."""
    w = np.asarray(w, dtype=float)
    contrib = w * np.asarray(predictor_row, dtype=float)
    out = np.zeros(n_factors, dtype=float)
    np.add.at(out, np.asarray(factor_index, dtype=int), contrib)
    return out


def rescale_rotation(implied: np.ndarray) -> np.ndarray:
    """Rescale implied per-factor weights so their gross (sum of |·|) equals 1.

    This is layer 3: the book only *rotates* between factors — the total absolute
    exposure across factors is pinned to 1 each period, so timing never sneaks in
    extra leverage. An all-zero book is returned unchanged."""
    implied = np.asarray(implied, dtype=float)
    gross = float(np.sum(np.abs(implied)))
    if gross <= 0.0:
        return implied
    return implied / gross
