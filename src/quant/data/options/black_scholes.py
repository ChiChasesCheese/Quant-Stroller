"""Black-Scholes price + greeks + implied-vol inversion — the pricing core for a
crypto options book (spec 2026-07-22-crypto-options-book-design, Phase qs-cob2).

Pure, vectorized functions on floats or numpy arrays — no I/O, no network, unit-tested
against analytic identities (put-call parity, ATM deltas, sign of vega/gamma). This
generalizes the ATM ``spot ≈ strike`` shortcut in :func:`quant.data.options.provider.
bs_implied_vol` (which stays as-is, serving the CN ATM-IV panel) to a full surface that
takes a real spot/forward and returns the greeks the hedger needs.

Crypto convention. Deribit prices options off the *forward* with the coin as numeraire;
the clean way to reuse standard Black-Scholes here is Black-76 — pass the forward price as
``spot`` and ``r=0`` (the forward already discounts carry/funding). With a genuine spot and
a nonzero rate the classic Black-Scholes-Merton formulas apply unchanged. Both are exact
special cases of the ``(spot, r)`` parameters below; the caller picks the convention.

Units: ``t`` is year-fraction to expiry, ``sigma`` an annualized vol *fraction* (0.80 =
80%), ``vega`` is per 1.00 change in sigma (divide by 100 for per vol-point), ``theta`` is
per year (divide by 365 for per calendar day)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy.stats import norm


@dataclass(frozen=True)
class Greeks:
    """Black-Scholes price and the first-order greeks, elementwise on the inputs.

    ``delta`` = ∂price/∂spot, ``gamma`` = ∂²price/∂spot², ``vega`` = ∂price/∂sigma (per
    1.00 vol), ``theta`` = ∂price/∂t as time *decays* (per year, typically negative for a
    long option). Each field mirrors the broadcast shape of the pricing inputs."""

    price: NDArray[np.float64]
    delta: NDArray[np.float64]
    gamma: NDArray[np.float64]
    vega: NDArray[np.float64]
    theta: NDArray[np.float64]


def _d1_d2(
    spot: NDArray[np.float64],
    strike: NDArray[np.float64],
    t: NDArray[np.float64],
    sigma: NDArray[np.float64],
    r: float,
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    """The Black-Scholes ``d1``/``d2`` plus ``sigma*sqrt(t)``, guarded against t/sigma->0."""
    vol_t = np.asarray(np.maximum(sigma * np.sqrt(np.maximum(t, 0.0)), 1e-12), dtype=np.float64)
    d1 = np.asarray((np.log(spot / strike) + (r + sigma**2 / 2.0) * t) / vol_t, dtype=np.float64)
    d2 = np.asarray(d1 - vol_t, dtype=np.float64)
    return d1, d2, vol_t


def black_scholes_price(
    spot: ArrayLike,
    strike: ArrayLike,
    t: ArrayLike,
    sigma: ArrayLike,
    *,
    is_call: ArrayLike,
    r: float = 0.0,
) -> NDArray[np.float64]:
    """Black-Scholes(-Merton) option price. ``is_call`` a bool (or bool array).

    Call = ``S*N(d1) - K*e^{-rT}*N(d2)``; put by parity. Reduces to Black-76 with the
    forward passed as ``spot`` and ``r=0``."""
    s = np.asarray(spot, dtype=float)
    k = np.asarray(strike, dtype=float)
    tt = np.asarray(t, dtype=float)
    sig = np.asarray(sigma, dtype=float)
    call = np.asarray(is_call, dtype=bool)
    d1, d2, _ = _d1_d2(s, k, tt, sig, r)
    disc = np.exp(-r * tt)
    call_p = s * norm.cdf(d1) - k * disc * norm.cdf(d2)
    put_p = k * disc * norm.cdf(-d2) - s * norm.cdf(-d1)
    return np.asarray(np.where(call, call_p, put_p), dtype=np.float64)


def black_scholes_greeks(
    spot: ArrayLike,
    strike: ArrayLike,
    t: ArrayLike,
    sigma: ArrayLike,
    *,
    is_call: ArrayLike,
    r: float = 0.0,
) -> Greeks:
    """Price + delta/gamma/vega/theta in one pass (shared ``d1``/``d2``).

    gamma and vega are right-agnostic; delta and theta split call/put. theta is the
    time-decay derivative per year (negative for long options in the usual case)."""
    s = np.asarray(spot, dtype=float)
    k = np.asarray(strike, dtype=float)
    tt = np.asarray(t, dtype=float)
    sig = np.asarray(sigma, dtype=float)
    call = np.asarray(is_call, dtype=bool)
    d1, d2, vol_t = _d1_d2(s, k, tt, sig, r)
    disc = np.exp(-r * tt)
    pdf_d1 = norm.pdf(d1)
    sqrt_t = np.maximum(np.sqrt(np.maximum(tt, 0.0)), 1e-12)

    price = np.where(
        call,
        s * norm.cdf(d1) - k * disc * norm.cdf(d2),
        k * disc * norm.cdf(-d2) - s * norm.cdf(-d1),
    )
    delta = np.where(call, norm.cdf(d1), norm.cdf(d1) - 1.0)
    gamma = pdf_d1 / (s * vol_t)
    vega = s * pdf_d1 * sqrt_t
    decay = -(s * pdf_d1 * sig) / (2.0 * sqrt_t)
    theta = np.where(
        call,
        decay - r * k * disc * norm.cdf(d2),
        decay + r * k * disc * norm.cdf(-d2),
    )
    return Greeks(price=price, delta=delta, gamma=gamma, vega=vega, theta=theta)


def _black_iv_solver() -> tuple[Callable[..., float], type[BaseException]]:
    """Lazy handle on vollib's Black-76 inverter + its "no solution" exception base.

    Kept out of module import so the core install stays extra-free (same pattern as cvxpy in
    ``quant.risk.optimize``); the error names the exact command that fixes a missing extra."""
    try:
        from py_lets_be_rational.exceptions import VolatilityValueException
        from vollib.black.implied_volatility import implied_volatility
    except ImportError as exc:  # pragma: no cover - exercised only without the extra
        raise RuntimeError(
            "implied_vol needs the [options] extra (vollib, Jäckel 'Let's be rational'). "
            "Install it with `uv sync --extra options`."
        ) from exc
    return implied_volatility, VolatilityValueException


def implied_vol(
    spot: ArrayLike,
    strike: ArrayLike,
    t: ArrayLike,
    price: ArrayLike,
    *,
    is_call: ArrayLike,
    r: float = 0.0,
) -> NDArray[np.float64]:
    """Invert the BS price for sigma, elementwise, via vollib ([options] extra).

    Unlike the ATM ``spot ≈ strike`` inversion in ``provider.bs_implied_vol``, this uses the
    genuine spot/forward and strike, so away-from-money strikes invert correctly. The solver is
    Peter Jäckel's "Let's be rational" rational approximation (one shot to machine precision) on
    the Black-76 form: a BSM price on ``spot`` with rate ``r`` is exactly the discounted Black-76
    price on the forward ``spot·e^{rt}``, which is what gets handed to the library.

    **No solution -> NaN, never a fabricated number.** An element whose premium is below
    intrinsic, above the forward, non-positive, or already expired has no implied vol, and gets
    ``nan`` rather than a clipped bound — matching the sibling inverter
    :func:`quant.alpha.cn_option_variance.implied_vol`. Bad elements are isolated: the library's
    per-quote exception is caught elementwise so one arbitrage-violating row cannot abort a
    whole chain inversion."""
    solve, no_solution = _black_iv_solver()
    s, k, tt, target, call = np.broadcast_arrays(
        np.asarray(spot, dtype=float),
        np.asarray(strike, dtype=float),
        np.asarray(t, dtype=float),
        np.asarray(price, dtype=float),
        np.asarray(is_call, dtype=bool),
    )
    with np.errstate(over="ignore", invalid="ignore"):
        forward = s * np.exp(r * tt)
    well_posed = (
        np.isfinite(s)
        & np.isfinite(k)
        & np.isfinite(tt)
        & np.isfinite(target)
        & np.isfinite(forward)
        & (s > 0.0)
        & (k > 0.0)
        & (tt > 0.0)
        & (target > 0.0)
    )
    out = np.full(s.shape, np.nan, dtype=np.float64)
    for idx in np.ndindex(out.shape):
        if not well_posed[idx]:
            continue
        try:
            # the rational approximation divides by intermediates that underflow on dead
            # wings; the result is still exact there, so the warning is noise.
            with np.errstate(divide="ignore", over="ignore", invalid="ignore"):
                sigma = float(
                    solve(
                        float(target[idx]),
                        float(forward[idx]),
                        float(k[idx]),
                        r,
                        float(tt[idx]),
                        "c" if call[idx] else "p",
                    )
                )
        except no_solution:
            continue
        if np.isfinite(sigma) and sigma > 0.0:
            out[idx] = sigma
    return out
