"""Spectral-mass reading of a trend-following rule, and its cost-optimal span.

Isolated spike for scout ticket **qs-9m4h**. Nothing here is wired into ``src/quant``:
no ``Factor`` / ``Strategy`` registration, no ledger, no verdict.

The claim under test (NOT tested here — see the README)
------------------------------------------------------
A trend follower is a *linear filter* on past returns. Its expected PnL is therefore the
overlap between the filter's transfer function and the return spectrum — "excess spectral
mass at low frequency is trend-following alpha". If that is right, the whole design problem
(which span? how does cost move it?) collapses to a closed form, and the closed form is
falsifiable against a measured span/cost curve.

What this module is
-------------------
The identity, stated exactly, plus the AR(1) instance where every quantity has a closed
form so the identity can be checked against something other than itself.

**The rule.** ``s_t = sum_k h_k r_{t-k}`` — a position built from past returns only. For an
EWMA of span ``S``, ``h_k = (1 - lam) lam^k`` with ``lam = (S - 1) / (S + 1)``; a crossover
is the difference of two such filters, and its weights sum to zero (it cannot see a
constant drift).

**The identity.** With ``gamma(k)`` the return autocovariance and ``S(w)`` its spectral
density,

    E[s_t r_{t+1}] = sum_k h_k gamma(k+1) = (1/2pi) int H(w)* e^{iw} S(w) dw

— the same number computed in the lag domain and in the frequency domain
(Wiener-Khinchin). The second form is the "spectral mass" statement made precise, and the
two forms agreeing is the first thing the tests check.

**The AR(1) instance.** For ``r_t = phi r_{t-1} + e_t`` with ``Var(r) = sigma^2`` and an
EWMA position, all four moments are elementary:

    gross      G   = sigma^2 (1-lam) phi / (1 - lam phi)
    position   V_s = sigma^2 (1-lam)^2 (1 + phi lam) / ((1 - phi lam)(1 - lam^2))
    turnover   E|ds| = sqrt(2/pi) * sqrt((1-lam)^2 (sigma^2 + V_s - 2G))
    gross SR       = phi sqrt((1 - lam^2) / (1 - phi^2 lam^2))

The last line is worth staring at. It is maximised at ``lam = 0`` for every ``|phi| < 1``:
**with no costs the optimal trend filter is the shortest one, and its Sharpe is exactly
phi.** Every span longer than one bar is paid for by costs, not earned from the spectrum.
That is the sharpest form of the claim, and it is a closed form this module can be tested
against rather than a story.

Honesty
-------
No verdict. The Monte-Carlo checks below run the rule on AR(1) paths whose ``phi`` *we
chose*, purely to confirm the algebra; they are not evidence about markets. The net-Sharpe
formula also treats the cost term as a drag on the mean and ignores its (second-order)
contribution to the variance — stated here, and bounded by the Monte-Carlo test.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
from scipy import integrate, optimize

__all__ = [
    "ar1_gross_pnl",
    "ar1_gross_sharpe",
    "ar1_net_sharpe",
    "ar1_position_variance",
    "ar1_turnover",
    "cost_optimal_span",
    "crossover_weights",
    "ewma_position",
    "ewma_weights",
    "expected_pnl_from_acf",
    "expected_pnl_from_spectrum",
    "low_frequency_mass_share",
    "span_to_lambda",
    "spectral_mass",
    "transfer_function",
]

_F = npt.NDArray[np.float64]


# ------------------------------------------------------------------ filters


def span_to_lambda(span: float) -> float:
    """pandas' EWM convention: ``lam = (span - 1) / (span + 1)``; span 1 -> lam 0."""
    if span < 1.0:
        raise ValueError(f"span must be >= 1, got {span}")
    return (span - 1.0) / (span + 1.0)


def ewma_weights(span: float, n_terms: int = 512) -> _F:
    """Truncated EWMA impulse response ``h_k = (1 - lam) lam^k``, ``k = 0..n_terms-1``.

    Not renormalised: the truncation error is ``lam ** n_terms``, which the default makes
    negligible for any span a trader would use. Renormalising would silently change the
    filter being analysed.
    """
    if n_terms < 1:
        raise ValueError(f"n_terms must be >= 1, got {n_terms}")
    lam = span_to_lambda(span)
    return (1.0 - lam) * lam ** np.arange(n_terms, dtype=float)


def crossover_weights(fast_span: float, slow_span: float, n_terms: int = 512) -> _F:
    """Fast-minus-slow EWMA crossover. Weights sum to ~0: blind to a constant drift."""
    if not slow_span > fast_span:
        raise ValueError(f"need slow_span > fast_span, got {slow_span} <= {fast_span}")
    return ewma_weights(fast_span, n_terms) - ewma_weights(slow_span, n_terms)


def ewma_position(returns: _F, span: float) -> _F:
    """Causal EWMA position: ``s_t`` uses ``r_0..r_t`` and nothing later.

    Returned aligned to the return index, so the PnL of holding ``s_t`` into ``t+1`` is
    ``s[:-1] * returns[1:]``. Seeded with ``s_0 = (1-lam) r_0`` — the same recursion the
    closed forms assume, so simulation and algebra describe the same object.
    """
    arr = np.asarray(returns, dtype=float)
    if arr.ndim != 1:
        raise ValueError(f"returns must be 1-D, got shape {arr.shape}")
    if arr.size == 0:
        raise ValueError("returns is empty")
    lam = span_to_lambda(span)
    out = np.empty_like(arr)
    acc = 0.0
    for t, r in enumerate(arr):
        acc = lam * acc + (1.0 - lam) * r
        out[t] = acc
    return out


# ------------------------------------------------------------------ spectral quantities


def transfer_function(weights: _F, omegas: _F) -> npt.NDArray[np.complex128]:
    """``H(w) = sum_k h_k exp(-i w k)`` evaluated at each ``omega``."""
    h = np.asarray(weights, dtype=float)
    w = np.atleast_1d(np.asarray(omegas, dtype=float))
    lags = np.arange(h.size)
    return np.asarray(np.exp(-1j * np.outer(w, lags)) @ h, dtype=np.complex128)


def spectral_mass(weights: _F) -> float:
    """Total squared filter gain ``sum_k h_k^2``.

    By Parseval this equals ``(1/2pi) int_{-pi}^{pi} |H(w)|^2 dw`` — the identity the tests
    verify numerically, which is what licenses calling ``|H|^2`` a *mass*.
    """
    h = np.asarray(weights, dtype=float)
    return float(np.dot(h, h))


def low_frequency_mass_share(weights: _F, cutoff: float) -> float:
    """Share of ``|H|^2`` mass below ``cutoff`` radians, out of the band ``[0, pi]``.

    The concentration statistic the claim is about: a longer EWMA puts more of its response
    at low frequency, a crossover puts none of it at zero.
    """
    if not 0.0 < cutoff < np.pi:
        raise ValueError(f"cutoff must be in (0, pi), got {cutoff}")
    h = np.asarray(weights, dtype=float)

    def power(w: float) -> float:
        return float(abs(transfer_function(h, np.array([w]))[0]) ** 2)

    low, _ = integrate.quad(power, 0.0, cutoff, limit=200)
    total, _ = integrate.quad(power, 0.0, np.pi, limit=200)
    return float(low / total)


def expected_pnl_from_acf(weights: _F, autocovariance: _F) -> float:
    """``E[s_t r_{t+1}] = sum_k h_k gamma(k+1)`` — the lag-domain form.

    ``autocovariance[j]`` is ``gamma(j)``; it must reach at least ``len(weights) + 1``.
    """
    h = np.asarray(weights, dtype=float)
    gamma = np.asarray(autocovariance, dtype=float)
    if gamma.size < h.size + 1:
        raise ValueError(f"need autocovariance out to lag {h.size}, got {gamma.size - 1}")
    return float(np.dot(h, gamma[1 : h.size + 1]))


def expected_pnl_from_spectrum(weights: _F, spectral_density: object, n_grid: int = 4096) -> float:
    """``(1/2pi) int_{-pi}^{pi} Re[H(w)* e^{iw}] S(w) dw`` — the frequency-domain form.

    ``spectral_density`` is a callable ``w -> S(w)`` (two-sided, so that
    ``gamma(0) = (1/2pi) int S``). Trapezoid on a uniform grid; ``n_grid`` controls accuracy.
    Agreement with :func:`expected_pnl_from_acf` is Wiener-Khinchin and is asserted in the
    tests — it is the identity the whole "spectral mass" framing rests on.
    """
    if not callable(spectral_density):
        raise TypeError("spectral_density must be callable")
    w = np.linspace(-np.pi, np.pi, n_grid)
    h_w = transfer_function(np.asarray(weights, dtype=float), w)
    integrand = np.real(np.conj(h_w) * np.exp(1j * w)) * np.asarray(
        [float(spectral_density(x)) for x in w]
    )
    return float(np.trapezoid(integrand, w) / (2.0 * np.pi))


# ------------------------------------------------------------------ AR(1) closed forms


def _check_ar1(phi: float, lam: float) -> None:
    if not -1.0 < phi < 1.0:
        raise ValueError(f"phi must be in (-1, 1), got {phi}")
    if not 0.0 <= lam < 1.0:
        raise ValueError(f"lam must be in [0, 1), got {lam}")


def ar1_gross_pnl(phi: float, span: float, variance: float = 1.0) -> float:
    """``G = sigma^2 (1-lam) phi / (1 - lam phi)`` — expected per-period gross PnL."""
    lam = span_to_lambda(span)
    _check_ar1(phi, lam)
    return variance * (1.0 - lam) * phi / (1.0 - lam * phi)


def ar1_position_variance(phi: float, span: float, variance: float = 1.0) -> float:
    """``V_s = sigma^2 (1-lam)^2 (1 + phi lam) / ((1 - phi lam)(1 - lam^2))``."""
    lam = span_to_lambda(span)
    _check_ar1(phi, lam)
    return variance * (1.0 - lam) ** 2 * (1.0 + phi * lam) / ((1.0 - phi * lam) * (1.0 - lam**2))


def ar1_turnover(phi: float, span: float, variance: float = 1.0) -> float:
    """``E|ds|`` for the EWMA position under joint normality.

    ``ds_t = (1-lam)(r_t - s_{t-1})``, so ``Var(ds) = (1-lam)^2 (sigma^2 + V_s - 2G)`` and a
    zero-mean normal has ``E|X| = sqrt(2/pi) sd(X)``.
    """
    lam = span_to_lambda(span)
    _check_ar1(phi, lam)
    var_step = (1.0 - lam) ** 2 * (
        variance
        + ar1_position_variance(phi, span, variance)
        - 2.0 * ar1_gross_pnl(phi, span, variance)
    )
    return float(np.sqrt(2.0 / np.pi) * np.sqrt(max(var_step, 0.0)))


def ar1_gross_sharpe(phi: float, span: float) -> float:
    """``phi sqrt((1 - lam^2) / (1 - phi^2 lam^2))`` — scale-free, hence no ``variance``.

    Maximised at ``lam = 0`` (span 1) for every ``|phi| < 1``, where it equals ``phi``.
    """
    lam = span_to_lambda(span)
    _check_ar1(phi, lam)
    return float(phi * np.sqrt((1.0 - lam**2) / (1.0 - phi**2 * lam**2)))


def ar1_net_sharpe(phi: float, span: float, cost: float, variance: float = 1.0) -> float:
    """Per-period net Sharpe: ``(G - cost * E|ds|) / sqrt(V_s * sigma^2 + G^2)``.

    ``cost`` is charged per unit of position change, in the same units as the position (a
    position of 1.0 turned over fully costs ``cost``). The denominator is the exact variance
    of ``s_{t-1} r_t`` under joint normality (``Var(XY) = Var(X)Var(Y) + Cov(X,Y)^2``); the
    cost term's own contribution to the variance is **not** modelled — it is a second-order
    drag and the Monte-Carlo test bounds the error it causes.
    """
    if cost < 0.0:
        raise ValueError(f"cost must be non-negative, got {cost}")
    gross = ar1_gross_pnl(phi, span, variance)
    pos_var = ar1_position_variance(phi, span, variance)
    denom = np.sqrt(pos_var * variance + gross**2)
    if denom <= 0.0:
        raise ValueError("degenerate position — zero variance")
    return float((gross - cost * ar1_turnover(phi, span, variance)) / denom)


def cost_optimal_span(
    phi: float, cost: float, variance: float = 1.0, *, max_span: float = 500.0
) -> float:
    """The span maximising :func:`ar1_net_sharpe`, found on the closed form itself.

    A fully algebraic ``lam*`` does not exist in general — the ``E|ds|`` term carries a
    square root of a rational function — so the optimum of the *closed form* is located by a
    bounded 1-D search. Nothing is simulated and no data is touched; this is arithmetic on
    the formula. At ``cost = 0`` it returns ``1.0``, the algebraic answer.
    """
    if cost < 0.0:
        raise ValueError(f"cost must be non-negative, got {cost}")
    if max_span <= 1.0:
        raise ValueError(f"max_span must exceed 1, got {max_span}")
    result = optimize.minimize_scalar(
        lambda s: -ar1_net_sharpe(phi, float(s), cost, variance),
        bounds=(1.0, max_span),
        method="bounded",
        options={"xatol": 1e-6},
    )
    return float(result.x)
