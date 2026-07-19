"""Tests-as-spec for the multi-asset (matrix) Garleanu-Pedersen solution.

Source: NBER w15205 rev0 ("Dynamic Trading with Predictable Returns and Transaction
Costs"), whose objective discounts reward and cost with the same ``(1-rho)^t`` — the
convention the delivered scalar module transcribes (eq. 15 there == ``_gp_a`` verbatim).

Four anchors, in order of hardness:

1. **Scalar degeneracy** — with ``Lambda = lam*Sigma`` (the scalar module's stated
   convention) the trade matrix collapses to ``gp_trade_rate * I`` and the aim operator
   to a ``gp_aim_scale`` multiple, elementwise <= 1e-9.
2. **Paper reproduction** — the paper prints no full numeric calibration (Sigma for the
   15-commodity application is estimated from data, never tabulated), but Prop. 2
   eqs. (13)-(15) ARE a closed-form matrix solution for ``Lambda = lam*Sigma`` with
   general (non-commuting) ``Phi``; we transcribe them as literals and match <= 1e-9.
3. **Riccati validity** — symmetric PSD ``A_xx``, DARE residual <= 1e-8, and a
   stabilizing (non-explosive) ``I - M`` on a random non-proportional instance.
4. **Bellman optimality** — the affine policy beats locally perturbed policies on the
   realized discounted quadratic objective (the honest substitute for the missing
   numeric calibration).

Convention note (stated, not hidden): the delivered scalar ``gp_aim_scale`` is
``1/(1 + phi*a/gamma)`` while the paper's eq. (18) carries ``1/(1 + phi*(1-rho)*a/gamma)``.
The matrix aim follows the paper (it is the Bellman-exact form); the two coincide
exactly at ``rho = 0`` and map onto each other via ``phi -> (1-rho)*phi``.
"""

from __future__ import annotations

import numpy as np

from quant.portfolio.dynamic_trading import (
    gp_aim_matrix,
    gp_aim_scale,
    gp_position_path_matrix,
    gp_trade_matrix,
    gp_trade_rate,
)

GAMMA, LAM, RHO = 0.5, 2.0, 0.05  # the scalar module's verified worked-example triple


def _rand_pd(n: int, seed: int, scale: float = 1.0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    a = rng.normal(size=(n, n))
    return scale * (a @ a.T / n + np.eye(n))


def _rand_stable_phi(n: int, seed: int, lo: float = 0.05, hi: float = 0.35) -> np.ndarray:
    """Symmetric mean-reversion matrix with eigenvalues in [lo, hi] (stable factors)."""
    rng = np.random.default_rng(seed)
    q, _ = np.linalg.qr(rng.normal(size=(n, n)))
    return np.asarray(q @ np.diag(rng.uniform(lo, hi, size=n)) @ q.T)


def _dare_residual(
    axx: np.ndarray, gamma: float, sigma: np.ndarray, lam: np.ndarray, rho: float
) -> float:
    """Residual of the fixed point A_xx = q + beta*A_xx - G (G+Lambda)^-1 G, G = q + beta*A_xx."""
    beta = 1.0 - rho
    q = gamma * sigma
    g = q + beta * axx
    res = beta * axx - axx - g @ np.linalg.solve(g + lam, g) + q
    return float(np.max(np.abs(res)))


# ---- 1. scalar degeneracy (hard anchor: the delivered scalar module) --------


def test_trade_matrix_degenerates_to_scalar_rate_identity_sigma() -> None:
    n = 3
    m = gp_trade_matrix(GAMMA, np.eye(n), LAM * np.eye(n), RHO)
    expected = gp_trade_rate(GAMMA, LAM, RHO) * np.eye(n)
    assert np.max(np.abs(m - expected)) <= 1e-9


def test_trade_matrix_degenerates_for_cost_proportional_to_any_risk() -> None:
    # Lambda = lam*Sigma is the scalar module's stated convention; the collapse to
    # gp_trade_rate * I must hold for a *generic* PD Sigma, not just diagonal.
    sigma = _rand_pd(4, seed=7)
    m = gp_trade_matrix(GAMMA, sigma, LAM * sigma, RHO)
    expected = gp_trade_rate(GAMMA, LAM, RHO) * np.eye(4)
    assert np.max(np.abs(m - expected)) <= 1e-9


def test_trade_matrix_isotropic_sigma_rescales_the_scalar_cost() -> None:
    # Lambda = lam*I with Sigma = sigma2*I means the scalar-convention cost coefficient
    # is lam/sigma2 (Lambda = (lam/sigma2)*Sigma).
    sigma2 = 2.5
    m = gp_trade_matrix(GAMMA, sigma2 * np.eye(3), LAM * np.eye(3), RHO)
    expected = gp_trade_rate(GAMMA, LAM / sigma2, RHO) * np.eye(3)
    assert np.max(np.abs(m - expected)) <= 1e-9


def test_aim_matrix_degenerates_to_scalar_scale_times_markowitz() -> None:
    n, phi = 3, 0.1
    mkw = np.array([0.4, -1.2, 0.7])
    # rho = 0: paper eq. (18) and the delivered gp_aim_scale coincide exactly.
    h0 = gp_aim_matrix(GAMMA, np.eye(n), LAM * np.eye(n), 0.0, phi * np.eye(n))
    scale0 = gp_aim_scale(phi, GAMMA, LAM, 0.0)
    assert np.max(np.abs(h0 - scale0 * np.eye(n))) <= 1e-9
    assert np.max(np.abs(h0 @ mkw - scale0 * mkw)) <= 1e-9
    # rho > 0: the paper's (1-rho) enters as gp_aim_scale((1-rho)*phi, ...) — exact map.
    h = gp_aim_matrix(GAMMA, np.eye(n), LAM * np.eye(n), RHO, phi * np.eye(n))
    scale = gp_aim_scale((1.0 - RHO) * phi, GAMMA, LAM, RHO)
    assert np.max(np.abs(h - scale * np.eye(n))) <= 1e-9
    assert np.max(np.abs(h @ mkw - scale * mkw)) <= 1e-9


def test_aim_matrix_upweights_slow_decay_like_the_scalar_module() -> None:
    # Diagonal Phi with mixed speeds: slow signals keep more aim weight (Prop. 3).
    phi = np.diag([0.02, 0.4, 0.9])
    h = gp_aim_matrix(GAMMA, np.eye(3), LAM * np.eye(3), RHO, phi)
    d = np.diag(h)
    assert d[0] > d[1] > d[2] > 0.0
    assert d[0] < 1.0


# ---- 2. paper reproduction: Prop. 2 eqs. (13)-(15) in matrix form -----------


def test_paper_closed_form_matrix_solution_reproduced() -> None:
    # NBER w15205 rev0, Prop. 2, transcribed:
    #   (15)  a = (-(gamma+lam*rho) + sqrt((gamma+lam*rho)^2 + 4*gamma*lam*(1-rho))) / (2*(1-rho))
    #   (13)  x_t = (1 - a/lam) x_{t-1} + (a/lam) target_t          -> M = (a/lam) I
    #   (14)  target = (gamma*Sigma)^-1 B (I + a*(1-rho)/gamma * Phi)^-1 f_t
    # In asset space (B = gamma*Sigma, f = Markowitz path) eq. (14) is the aim operator
    #   H = (I + a*(1-rho)/gamma * Phi)^-1, valid for general non-commuting Phi.
    gamma, lam, rho = GAMMA, LAM, RHO
    sigma = _rand_pd(4, seed=5)
    phi = _rand_stable_phi(4, seed=6)
    assert np.max(np.abs(sigma @ phi - phi @ sigma)) > 1e-3  # genuinely non-commuting
    s = gamma + lam * rho
    a = (-s + np.sqrt(s * s + 4.0 * gamma * lam * (1.0 - rho))) / (2.0 * (1.0 - rho))
    m = gp_trade_matrix(gamma, sigma, lam * sigma, rho)
    assert np.max(np.abs(m - (a / lam) * np.eye(4))) <= 1e-9
    h = gp_aim_matrix(gamma, sigma, lam * sigma, rho, phi)
    h_paper = np.linalg.inv(np.eye(4) + (1.0 - rho) * a / gamma * phi)
    assert np.max(np.abs(h - h_paper)) <= 1e-9


# ---- 3. Riccati validity on a non-proportional random instance --------------


def test_riccati_solution_is_symmetric_psd_stabilizing() -> None:
    gamma, rho = 0.8, 0.02
    sigma = _rand_pd(4, seed=11)
    lam = _rand_pd(4, seed=12, scale=0.5)  # NOT proportional to sigma
    m = gp_trade_matrix(gamma, sigma, lam, rho)
    axx = lam @ m  # M = Lambda^-1 A_xx
    assert np.max(np.abs(axx - axx.T)) <= 1e-8 * max(1.0, float(np.max(np.abs(axx))))
    assert float(np.min(np.linalg.eigvalsh((axx + axx.T) / 2.0))) >= -1e-10
    assert _dare_residual((axx + axx.T) / 2.0, gamma, sigma, lam, rho) <= 1e-8
    assert float(np.max(np.abs(np.linalg.eigvals(np.eye(4) - m)))) < 1.0


def test_frictionless_limit_jumps_to_markowitz_and_infinite_cost_freezes() -> None:
    gamma, rho = 0.5, 0.05
    sigma = _rand_pd(3, seed=21)
    m_free = gp_trade_matrix(gamma, sigma, 1e-6 * np.eye(3), rho)
    assert np.max(np.abs(m_free - np.eye(3))) <= 1e-4  # Lambda -> 0: M -> I
    m_frozen = gp_trade_matrix(gamma, sigma, 1e6 * np.eye(3), rho)
    assert np.max(np.abs(m_frozen)) <= 1e-4  # Lambda -> inf: M -> 0
    h_free = gp_aim_matrix(gamma, sigma, 1e-6 * np.eye(3), rho, _rand_stable_phi(3, 22))
    assert np.max(np.abs(h_free - np.eye(3))) <= 1e-4  # costless aim = Markowitz itself


# ---- position path recursion ------------------------------------------------


def test_position_path_matrix_applies_the_recursion() -> None:
    rng = np.random.default_rng(31)
    n, t = 3, 40
    m = gp_trade_matrix(0.5, _rand_pd(n, 32), 2.0 * _rand_pd(n, 32), 0.05)
    aims = rng.normal(size=(t, n))
    path = gp_position_path_matrix(aims, m)
    assert path.shape == (t, n)
    # flat start: x_0 = M aim_0; thereafter x_t = (I-M) x_{t-1} + M aim_t
    assert np.allclose(path[0], m @ aims[0])
    prev = np.zeros(n)
    for i in range(t):
        prev = (np.eye(n) - m) @ prev + m @ aims[i]
        assert np.allclose(path[i], prev)
    # explicit x0 seeds the book; M = I tracks the aims exactly
    x0 = rng.normal(size=n)
    seeded = gp_position_path_matrix(aims, m, x0=x0)
    assert np.allclose(seeded[0], (np.eye(n) - m) @ x0 + m @ aims[0])
    assert np.allclose(gp_position_path_matrix(aims, np.eye(n)), aims)


# ---- 4. Bellman optimality: beat locally perturbed policies -----------------


def _objective(
    path: np.ndarray,
    alphas: np.ndarray,
    gamma: float,
    sigma: np.ndarray,
    lam: np.ndarray,
    beta: float,
) -> float:
    """Realized discounted objective: sum beta^t (x'alpha - gamma/2 x'Sigma x - 1/2 dx'Lambda dx)."""
    total, disc = 0.0, 1.0
    prev = np.zeros(path.shape[1])
    for t in range(path.shape[0]):
        x, dx = path[t], path[t] - prev
        total += disc * (x @ alphas[t] - 0.5 * gamma * x @ sigma @ x - 0.5 * dx @ lam @ dx)
        disc *= beta
        prev = x
    return total


def test_policy_beats_locally_perturbed_policies_and_naive_markowitz() -> None:
    # Seeded random stable instance, deterministic decaying signal (certainty
    # equivalence: the optimal LQ policy is noise-independent). Horizon long enough
    # that truncation end-effects (~decay^T squared) are far below the perturbation
    # deficit (~delta^2).
    gamma, rho = 0.8, 0.02
    beta = 1.0 - rho
    sigma = _rand_pd(3, seed=41)
    lam = _rand_pd(3, seed=42, scale=0.5)
    phi = _rand_stable_phi(3, seed=43, lo=0.05, hi=0.3)
    m = gp_trade_matrix(gamma, sigma, lam, rho)
    h = gp_aim_matrix(gamma, sigma, lam, rho, phi)

    t_len = 400
    mkw = np.empty((t_len, 3))
    mkw[0] = np.array([1.0, -0.8, 0.5])
    for t in range(1, t_len):
        mkw[t] = (np.eye(3) - phi) @ mkw[t - 1]
    alphas = mkw @ (gamma * sigma).T  # alpha_t = gamma * Sigma * markowitz_t
    aims = mkw @ h.T

    j_base = _objective(gp_position_path_matrix(aims, m), alphas, gamma, sigma, lam, beta)
    tol = 1e-9 * max(1.0, abs(j_base))

    rng = np.random.default_rng(44)
    for _ in range(6):
        e = rng.normal(size=(3, 3))
        e /= np.max(np.abs(e))
        for delta in (1e-3, 1e-2):
            j_m = _objective(
                gp_position_path_matrix(aims, m + delta * e), alphas, gamma, sigma, lam, beta
            )
            assert j_m <= j_base + tol
            aims_p = mkw @ (h + delta * e).T
            j_h = _objective(gp_position_path_matrix(aims_p, m), alphas, gamma, sigma, lam, beta)
            assert j_h <= j_base + tol

    # jumping straight onto the un-scaled Markowitz path each period pays too much cost
    j_naive = _objective(mkw.copy(), alphas, gamma, sigma, lam, beta)
    assert j_base > j_naive
