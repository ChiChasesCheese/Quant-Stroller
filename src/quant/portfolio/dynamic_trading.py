"""Garleanu-Pedersen dynamic trading with transaction costs (Journal of Finance, 2013).

Two principles, both closed-form: **aim in front of the target** and **trade partially
toward the aim**. The principled, cost-aware cousin of
:func:`quant.portfolio.construction.turnover_blend` (a fixed-``lam`` EMA on held weights):

- :func:`gp_trade_rate` — the fraction of the gap to the aim closed each period, *derived*
  from the cost/risk/discount trade-off rather than picked by hand (Proposition 2, eq. 9).
- :func:`gp_aim_scale` — the aim is the Markowitz target with each signal scaled by its own
  alpha-decay: persistent signals keep more weight, fast mean-reverting ones less, because
  the benefit of trading toward a signal that will soon vanish does not repay the cost
  (Proposition 4, eq. 15).
- :func:`gp_position_path` — apply the recursion ``x_t = (1-rate)·x_{t-1} + rate·aim_t`` to
  a stream of Markowitz targets (Proposition 2, eq. 10), starting from a flat book.

The scalar results assume the cost matrix is proportional to risk (``Lambda = lam·Sigma``),
the case the paper solves in closed form. Verified against the paper's worked example
(``gamma=0.5, lam=2, rho=0.05``).

The matrix functions drop that proportionality: N assets with an arbitrary PD cost matrix
``Lambda`` are traded jointly through the stabilizing solution ``A_xx`` of the discrete
algebraic Riccati equation (the general case the paper reduces to a matrix Riccati):

- :func:`gp_trade_matrix` — the N x N trade-rate matrix ``M = Lambda^-1 A_xx``; the book
  moves ``x_t = (I - M) x_{t-1} + M aim_t``. Reduces to ``gp_trade_rate·I`` when
  ``Lambda = lam·Sigma`` (Proposition 2, eq. 13).
- :func:`gp_aim_matrix` — the aim operator: the geometric matrix sum of expected future
  Markowitz portfolios, weighted so slower-decaying (small ``Phi``) directions keep more
  aim weight. For ``Lambda = lam·Sigma`` it collapses to the paper's closed form
  ``(I + a(1-rho)/gamma·Phi)^-1`` (eq. 14).
- :func:`gp_position_path_matrix` — apply the matrix recursion along an aim path.

Equation numbers follow the NBER w15205 rev0 text, whose objective discounts reward and
cost with the same ``(1-rho)^t`` — the convention the scalar ``_gp_a`` transcribes. One
known wrinkle: the delivered scalar ``gp_aim_scale`` omits the paper's ``(1-rho)`` factor
on the decay term (eq. 18); the matrix aim keeps it (Bellman-exact), so the scalar
reduction is ``gp_aim_scale((1-rho)·phi, ...)`` — identical at ``rho = 0``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _gp_a(gamma: float, lam: float, rho: float) -> float:
    """The scalar ``a`` of Proposition 2 eq. 9 (the un-normalized trade-rate coefficient)."""
    s = gamma + lam * rho
    return float((-s + np.sqrt(s * s + 4.0 * gamma * lam * (1.0 - rho))) / (2.0 * (1.0 - rho)))


def gp_trade_rate(gamma: float, lam: float, rho: float) -> float:
    """Optimal proportional trading rate ``a/lam`` (Garleanu-Pedersen Prop. 2, eq. 9).

    The fraction of the distance to the aim portfolio to close each period. ``gamma`` is risk
    aversion, ``lam`` the transaction-cost coefficient (``Lambda = lam·Sigma``), ``rho`` the
    per-period discount rate. The rate is always in ``(0, 1)``: it falls as costs ``lam`` rise
    (trade more slowly) and rises with risk aversion ``gamma`` (stay closer to target);
    frictionless (``lam -> 0``) drives it to 1 (jump straight to the Markowitz portfolio)."""
    return float(_gp_a(gamma, lam, rho) / lam)


def gp_aim_scale(phi: float, gamma: float, lam: float, rho: float) -> float:
    """Alpha-decay weight applied to a signal in the aim portfolio (Prop. 4, eq. 15).

    ``scale = 1 / (1 + phi·a/gamma)`` where ``phi`` is the signal's mean-reversion (alpha
    decay) speed and ``a`` the Proposition-2 coefficient. A permanent signal (``phi=0``) keeps
    full weight; faster-decaying signals are scaled down, so the investor trades more
    aggressively on persistent signals than on fleeting ones."""
    a = _gp_a(gamma, lam, rho)
    return float(1.0 / (1.0 + phi * a / gamma))


def gp_position_path(
    markowitz: pd.DataFrame,
    *,
    gamma: float,
    lam: float,
    rho: float,
    decay: pd.Series | None = None,
) -> pd.DataFrame:
    """Trade partially toward the (alpha-decay-scaled) aim each period (Prop. 2, eq. 10).

    ``markowitz`` is the stream of frictionless target weights ``(dates x assets)``. The aim is
    that target with each column scaled by :func:`gp_aim_scale` when a per-asset ``decay``
    (mean-reversion speed) is supplied, else the target itself. Starting from a flat book, the
    held weights follow ``x_t = (1 - rate)·x_{t-1} + rate·aim_t`` with ``rate`` from
    :func:`gp_trade_rate`. Causal: ``x_t`` uses only the aim through ``t`` and the prior book."""
    rate = gp_trade_rate(gamma, lam, rho)
    aim = markowitz
    if decay is not None:
        a = _gp_a(gamma, lam, rho)
        scales = 1.0 / (1.0 + decay.reindex(markowitz.columns).fillna(0.0) * a / gamma)
        aim = markowitz.mul(scales, axis=1)
    aim_vals = aim.fillna(0.0).to_numpy(dtype=float)
    out = np.empty_like(aim_vals)
    prev = np.zeros(aim_vals.shape[1], dtype=float)
    for i in range(aim_vals.shape[0]):
        prev = (1.0 - rate) * prev + rate * aim_vals[i]
        out[i] = prev
    return pd.DataFrame(out, index=markowitz.index, columns=markowitz.columns)


def _gp_axx(gamma: float, sigma: np.ndarray, lam: np.ndarray, rho: float) -> np.ndarray:
    """Stabilizing Riccati solution ``A_xx`` of the matrix Garleanu-Pedersen problem.

    The trading problem is the discrete LQ control: state = the held book ``x_{t-1}``,
    control = the trade ``dx``, dynamics ``x_t = x_{t-1} + dx``, per-period cost
    ``gamma/2·x'Sigma x + 1/2·dx'Lambda dx`` discounted by ``1-rho`` (alphas are linear and
    do not touch the quadratic block). Folding the discount into the transition
    (``A = B = sqrt(1-rho)·I``) gives a standard DARE with cross term ``S = gamma·Sigma``,
    whose stabilizing solution satisfies the paper's fixed point
    ``A_xx = Lambda (Lambda + G)^-1 G`` with ``G = gamma·Sigma + (1-rho)·A_xx`` — the exact
    matrix form of the scalar quadratic behind :func:`_gp_a` (eq. 15)."""
    from scipy.linalg import solve_discrete_are

    q = gamma * np.asarray(sigma, dtype=float)
    lam_arr = np.asarray(lam, dtype=float)
    scaled_eye = float(np.sqrt(1.0 - rho)) * np.eye(q.shape[0])
    axx = np.asarray(solve_discrete_are(scaled_eye, scaled_eye, q, q + lam_arr, s=q), dtype=float)
    return np.asarray((axx + axx.T) / 2.0, dtype=float)


def gp_trade_matrix(gamma: float, sigma: np.ndarray, lam: np.ndarray, rho: float) -> np.ndarray:
    """Optimal N x N trade-rate matrix ``M = Lambda^-1 A_xx`` (Prop. 2 in matrix form).

    ``sigma`` is the return covariance ``Sigma``, ``lam`` the PD transaction-cost matrix
    ``Lambda`` (no proportionality to ``Sigma`` required), ``gamma`` risk aversion, ``rho``
    the per-period discount rate. The book follows ``x_t = (I - M) x_{t-1} + M aim_t``;
    ``I - M = (Lambda + G)^-1 Lambda`` always has spectral radius < 1 (non-explosive).
    Frictionless ``Lambda -> 0`` drives ``M -> I`` (jump straight to the aim);
    ``Lambda -> inf`` freezes the book. For ``Lambda = lam·Sigma`` it reduces to
    ``gp_trade_rate·I`` (eq. 13)."""
    lam_arr = np.asarray(lam, dtype=float)
    axx = _gp_axx(gamma, sigma, lam_arr, rho)
    return np.asarray(np.linalg.solve(lam_arr, axx), dtype=float)


def gp_aim_matrix(
    gamma: float, sigma: np.ndarray, lam: np.ndarray, rho: float, phi: np.ndarray
) -> np.ndarray:
    """Aim operator ``H``: ``aim_t = H @ markowitz_t`` (Props. 2-4 in matrix form).

    ``phi`` is the mean-reversion matrix of the *Markowitz path* in asset space
    (``E_t[markowitz_{t+k}] = (I - Phi)^k markowitz_t``; for factor models pass the induced
    asset-space decay). The aim is the geometric matrix sum of expected future Markowitz
    portfolios, ``H = sum_k (I-Z)^k Z (I-Phi)^k`` with ``Z = (gamma·Sigma + (1-rho)A_xx)^-1
    gamma·Sigma`` — the recursion "aim = Z·Markowitz + (I-Z)·E[next aim]": slower-decaying
    directions keep more weight because they will still be worth holding tomorrow. For
    ``Lambda = lam·Sigma`` this collapses to the paper's ``(I + a(1-rho)/gamma·Phi)^-1``
    (eq. 14), whose scalar per-factor form is ``gp_aim_scale((1-rho)·phi, ...)`` (eq. 18).
    Evaluated by doubling (``S <- S + L S R``, ``L <- L^2``, ``R <- R^2``), which needs —
    and checks — ``spectral_radius(I-Z)·spectral_radius(I-Phi) < 1``."""
    q = gamma * np.asarray(sigma, dtype=float)
    axx = _gp_axx(gamma, sigma, lam, rho)
    g = q + (1.0 - rho) * axx
    z = np.asarray(np.linalg.solve(g, q), dtype=float)
    left = np.eye(q.shape[0]) - z
    right = np.eye(q.shape[0]) - np.asarray(phi, dtype=float)
    radius = float(
        np.max(np.abs(np.linalg.eigvals(left))) * np.max(np.abs(np.linalg.eigvals(right)))
    )
    if radius >= 1.0:
        raise ValueError(
            "aim series diverges: spectral_radius(I-Z) * spectral_radius(I-Phi) = "
            f"{radius:.4f} >= 1 (is Phi a stable mean-reversion matrix?)"
        )
    h = z.copy()
    for _ in range(100):
        step = left @ h @ right
        h += step
        if float(np.max(np.abs(step))) <= 1e-15 * max(1.0, float(np.max(np.abs(h)))):
            break
        left = left @ left
        right = right @ right
    return h


def gp_position_path_matrix(
    aims: np.ndarray, m: np.ndarray, x0: np.ndarray | None = None
) -> np.ndarray:
    """Apply ``x_t = (I - M) x_{t-1} + M aim_t`` along a ``(T, N)`` aim path.

    ``m`` is the trade-rate matrix from :func:`gp_trade_matrix`, ``aims`` the stream of aim
    portfolios (rows = periods, e.g. Markowitz targets through :func:`gp_aim_matrix`), and
    ``x0`` the starting book (flat if omitted). Causal: row ``t`` uses only aims through
    ``t`` and the prior book."""
    aim_vals = np.asarray(aims, dtype=float)
    m_arr = np.asarray(m, dtype=float)
    hold = np.eye(m_arr.shape[0]) - m_arr
    prev = np.zeros(m_arr.shape[0]) if x0 is None else np.asarray(x0, dtype=float)
    out = np.empty_like(aim_vals)
    for i in range(aim_vals.shape[0]):
        prev = hold @ prev + m_arr @ aim_vals[i]
        out[i] = prev
    return out
