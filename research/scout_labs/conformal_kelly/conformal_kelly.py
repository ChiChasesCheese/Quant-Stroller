"""Conformal-interval-width-scaled fractional Kelly sizing.

Isolated spike for scout ticket **qs-g6ri**. Nothing here is wired into ``src/quant``:
no ``Strategy`` registration, no ledger, no verdict.

The claim under test (NOT tested here — see the README)
------------------------------------------------------
Split conformal prediction turns *any* point forecaster into an interval forecaster with a
finite-sample marginal coverage guarantee that assumes only exchangeability — no model, no
distribution, no asymptotics. The width of that interval is a model-free read on how
uncertain the forecaster currently is. The idea is to use it as the *scale* of a fractional
Kelly bet: narrow interval -> size up, wide interval -> size down. That is an **overlay**
in this repo's vocabulary — it reshapes the distribution of an existing signal's returns and
must be judged against the un-overlaid book, never on the alpha leaderboard.

What this module is
-------------------
The two halves, each exactly as their closed forms define them, and the composition:

* **Split conformal.** Given ``n`` calibration residuals and level ``alpha``, the half-width
  is the ``ceil((n + 1) * (1 - alpha))``-th smallest absolute residual. When that rank
  exceeds ``n`` the guarantee cannot be met at any finite width and the half-width is
  ``inf`` — which this module propagates as *zero position*, not as a silently clipped one.
  Theorem (Vovk; Lei et al. 2018): for exchangeable data the resulting interval covers with
  probability at least ``1 - alpha``, for every ``n``, with no assumptions on the forecaster.
* **Kelly.** ``f* = mu / sigma^2`` maximises the quadratic growth proxy
  ``g(f) = f * mu - f^2 * sigma^2 / 2``. Fractional Kelly multiplies it by ``c < 1``.
* **The overlay.** ``scale = clip((w_ref / w) ** gamma, floor, cap)`` and the sized
  fraction is ``c * scale * f*``. ``gamma = 1`` is the natural reading (position inversely
  proportional to interval width); ``gamma`` is exposed because it is the one free parameter
  and must be *declared as a searched dimension*, not tuned quietly.

Causality
---------
Every function is a pure function of the residuals handed to it, and
:func:`rolling_conformal_halfwidths` is written so that the value at index ``t`` uses only
residuals strictly before ``t``. That property is asserted in the tests: an overlay that
peeks at its own realised error is the classic way this idea would fake a result.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

__all__ = [
    "ConformalInterval",
    "conformal_interval",
    "conformal_kelly_fraction",
    "growth_rate",
    "kelly_fraction",
    "rolling_conformal_halfwidths",
    "split_conformal_halfwidth",
    "width_scale",
]

_F = npt.NDArray[np.float64]


@dataclass(frozen=True)
class ConformalInterval:
    """A prediction interval and the half-width it was built from."""

    lower: _F
    upper: _F
    halfwidth: float

    @property
    def width(self) -> float:
        return 2.0 * self.halfwidth


def split_conformal_halfwidth(calibration_residuals: _F, alpha: float) -> float:
    """Split-conformal half-width at level ``alpha`` (absolute-residual score).

    The rank is ``ceil((n + 1) * (1 - alpha))`` — the ``+1`` is the finite-sample correction
    that makes the coverage guarantee exact rather than asymptotic. If that rank exceeds
    ``n`` (too few calibration points for the level asked) the half-width is ``inf``:
    the guarantee is unattainable and the honest answer is an infinite interval, which this
    module's sizing maps to a zero position.
    """
    res = np.abs(np.asarray(calibration_residuals, dtype=float))
    if res.ndim != 1:
        raise ValueError(f"calibration_residuals must be 1-D, got shape {res.shape}")
    if res.size == 0:
        raise ValueError("calibration_residuals is empty")
    if not np.isfinite(res).all():
        raise ValueError("calibration_residuals contains NaN/inf")
    if not 0.0 < alpha < 1.0:
        raise ValueError(f"alpha must be in (0, 1), got {alpha}")
    n = res.size
    rank = int(np.ceil((n + 1) * (1.0 - alpha)))
    if rank > n:
        return float("inf")
    return float(np.sort(res)[rank - 1])


def conformal_interval(predictions: _F, halfwidth: float) -> ConformalInterval:
    """Symmetric interval ``prediction +/- halfwidth`` around each point forecast."""
    pred = np.asarray(predictions, dtype=float)
    if halfwidth < 0.0:
        raise ValueError(f"halfwidth must be non-negative, got {halfwidth}")
    return ConformalInterval(lower=pred - halfwidth, upper=pred + halfwidth, halfwidth=halfwidth)


def rolling_conformal_halfwidths(residuals: _F, window: int, alpha: float) -> _F:
    """Causal rolling half-widths: entry ``t`` calibrates on ``residuals[t-window:t]``.

    The first ``window`` entries are ``nan`` (no calibration set yet). Entry ``t`` never
    touches ``residuals[t]`` or anything after it — this is the no-look-ahead property the
    whole overlay stands or falls on, and it is asserted directly in the tests.
    """
    res = np.asarray(residuals, dtype=float)
    if res.ndim != 1:
        raise ValueError(f"residuals must be 1-D, got shape {res.shape}")
    if window < 1:
        raise ValueError(f"window must be >= 1, got {window}")
    out = np.full(res.size, np.nan, dtype=float)
    for t in range(window, res.size):
        out[t] = split_conformal_halfwidth(res[t - window : t], alpha)
    return out


def kelly_fraction(mu: float, variance: float) -> float:
    """Growth-optimal leverage ``mu / sigma^2`` for one edge.

    Sign is preserved: a negative edge gives a negative (short) fraction. A non-positive
    variance is a broken input, not a licence for infinite leverage, so it raises.
    """
    if not variance > 0.0:
        raise ValueError(f"variance must be positive, got {variance}")
    return float(mu) / float(variance)


def growth_rate(fraction: float, mu: float, variance: float) -> float:
    """Quadratic (continuous-time) log-growth proxy ``f*mu - f^2*sigma^2/2``.

    Its argmax is exactly ``kelly_fraction(mu, variance)`` — that identity is what makes the
    closed form testable without simulating a wealth path.
    """
    if not variance > 0.0:
        raise ValueError(f"variance must be positive, got {variance}")
    return float(fraction) * float(mu) - 0.5 * float(fraction) ** 2 * float(variance)


def width_scale(
    halfwidth: float,
    reference_halfwidth: float,
    *,
    gamma: float = 1.0,
    floor: float = 0.0,
    cap: float = 1.0,
) -> float:
    """``clip((w_ref / w) ** gamma, floor, cap)`` — the interval-width position multiplier.

    ``cap`` defaults to 1.0 so the overlay can only ever *cut* risk relative to the base
    fractional Kelly. Letting it lever up (``cap > 1``) is a materially different claim and
    has to be asked for explicitly.
    """
    if not reference_halfwidth > 0.0:
        raise ValueError(f"reference_halfwidth must be positive, got {reference_halfwidth}")
    if not floor >= 0.0 or not cap >= floor:
        raise ValueError(f"need 0 <= floor <= cap, got floor={floor}, cap={cap}")
    if halfwidth < 0.0:
        raise ValueError(f"halfwidth must be non-negative, got {halfwidth}")
    if not np.isfinite(halfwidth):
        return floor  # unattainable coverage -> smallest allowed position
    if halfwidth == 0.0:
        return cap
    return float(np.clip((reference_halfwidth / halfwidth) ** gamma, floor, cap))


def conformal_kelly_fraction(
    mu: float,
    variance: float,
    halfwidth: float,
    reference_halfwidth: float,
    *,
    base_fraction: float = 0.5,
    gamma: float = 1.0,
    floor: float = 0.0,
    cap: float = 1.0,
) -> float:
    """``base_fraction * width_scale(...) * kelly_fraction(mu, variance)``.

    ``base_fraction`` is the ordinary fractional-Kelly haircut (0.5 = half Kelly); the
    conformal scale multiplies it. The result therefore never exceeds ``base_fraction * f*``
    while ``cap <= 1``.
    """
    if not 0.0 < base_fraction <= 1.0:
        raise ValueError(f"base_fraction must be in (0, 1], got {base_fraction}")
    scale = width_scale(halfwidth, reference_halfwidth, gamma=gamma, floor=floor, cap=cap)
    return base_fraction * scale * kelly_fraction(mu, variance)
