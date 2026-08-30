"""Shadow-before-swap: an anytime-valid paired-NLL gate for replacing a live model.

Isolated spike for scout ticket **qs-3c2x**. Nothing here is wired into ``src/quant``:
no ``promote`` / ``incubation_gate`` change, no ledger, no verdict.

The claim under test (NOT tested here — see the README)
------------------------------------------------------
Periodic blind retraining swaps a working model for a challenger on a *calendar*, which is
not evidence. The alternative: run the challenger in **shadow** (it forecasts, it holds no
capital), score both on the same realised outcomes, and swap only when the paired
log-likelihood difference is significant. The catch is that "watch until it looks
significant" is optional stopping, and a fixed-sample p-value does not survive it — peeking
every day at alpha = 0.05 rejects the null with probability approaching 1.

The fix is an **e-process** rather than a p-value. Let ``d_t`` be the per-period paired NLL
difference (incumbent minus challenger, so positive means the challenger predicted better),
clipped to ``[-c, c]``. Under the null "the challenger is no better", ``E[d] <= 0``, and
Hoeffding's lemma gives, for ``X`` in ``[-c, c]`` with ``E[X] <= 0``::

    E[exp(lam * X)] <= exp(lam^2 * c^2 / 2)

so ``E_t = exp(lam * sum_{i<=t} d_i - t * lam^2 * c^2 / 2)`` is a non-negative
supermartingale with ``E_0 = 1``. **Ville's inequality** then bounds the probability that it
*ever* crosses ``1/alpha``::

    P( exists t : E_t >= 1/alpha )  <=  alpha

That is a type-I guarantee valid at every stopping time — you may look every day, forever,
and the false-swap rate is still at most ``alpha``. It is the property that makes
"shadow until convinced" a legitimate protocol instead of a licence to peek, and it is what
the tests below verify by Monte Carlo.

Design decisions worth naming
-----------------------------
* **Clipping is mandatory and reported.** The guarantee needs bounded increments. A model
  that blows up on one observation would otherwise buy an unbounded e-value from a single
  outlier. ``clip`` is a declared parameter and the number of clipped observations is
  returned, so a run that is mostly clipping is visibly not the run that was intended.
* **``lam`` is pre-registered, not fitted.** It is derived from a declared ``target_effect``
  (the per-period NLL gain worth switching for) as ``lam = target_effect / c^2``. Choosing
  ``lam`` after seeing the data would void the guarantee.
* **``min_obs`` is a floor, never a ceiling.** The gate cannot fire before the shadow period
  has run its declared minimum, no matter how strong the evidence — a shadow model has not
  yet met a regime change.
* **The gate only ever licenses a swap.** It says nothing about whether either model is any
  good; both may be worthless. That question belongs to the research gate.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

__all__ = [
    "SwapDecision",
    "evaluate_swap",
    "gaussian_nll",
    "paired_nll_difference",
]

_F = npt.NDArray[np.float64]

_LOG_2PI = float(np.log(2.0 * np.pi))


def gaussian_nll(outcomes: _F, mu: _F, sigma: _F) -> _F:
    """Per-observation Gaussian negative log-likelihood ``-log N(y; mu, sigma)``.

    Vectorised and elementwise; ``sigma`` may be a scalar or an array. A non-positive
    ``sigma`` is a broken forecast, not a licence for an infinite likelihood, so it raises.
    """
    y = np.asarray(outcomes, dtype=float)
    m = np.broadcast_to(np.asarray(mu, dtype=float), y.shape)
    s = np.broadcast_to(np.asarray(sigma, dtype=float), y.shape)
    if not np.isfinite(y).all() or not np.isfinite(m).all() or not np.isfinite(s).all():
        raise ValueError("outcomes/mu/sigma contain NaN or inf")
    if bool((s <= 0.0).any()):
        raise ValueError("sigma must be strictly positive")
    return 0.5 * (_LOG_2PI + 2.0 * np.log(s) + ((y - m) / s) ** 2)


def paired_nll_difference(
    outcomes: _F,
    incumbent_mu: _F,
    incumbent_sigma: _F,
    challenger_mu: _F,
    challenger_sigma: _F,
) -> _F:
    """``d_t = NLL_incumbent(t) - NLL_challenger(t)`` — positive means challenger better.

    Paired on the *same* realised outcome, which removes the common difficulty of the period
    and is why this is far more powerful than comparing two unpaired loss averages.
    """
    inc = gaussian_nll(outcomes, incumbent_mu, incumbent_sigma)
    cha = gaussian_nll(outcomes, challenger_mu, challenger_sigma)
    return inc - cha


@dataclass(frozen=True)
class SwapDecision:
    """The gate's answer, with every input needed to re-derive it.

    Attributes:
        swap: whether the challenger earned the swap.
        stopped_at: index (0-based) of the observation at which the boundary was crossed.
        e_values: the full e-process path — inspectable, and the thing to plot.
        max_e_value: running maximum of the path up to the decision.
        threshold: ``1 / alpha``, the Ville boundary.
        n_obs: how many paired observations were supplied.
        n_clipped: how many of them hit the ``clip`` bound.
        clip: the bound used.
        lam: the pre-registered tilt.
        min_obs: the shadow-period floor.
    """

    swap: bool
    stopped_at: int | None
    e_values: _F
    max_e_value: float
    threshold: float
    n_obs: int
    n_clipped: int
    clip: float
    lam: float
    min_obs: int


def evaluate_swap(
    differences: _F,
    *,
    alpha: float = 0.05,
    min_obs: int = 30,
    clip: float = 0.25,
    target_effect: float = 0.05,
) -> SwapDecision:
    """Run the anytime-valid gate over a paired-difference series.

    Args:
        differences: ``d_t`` from :func:`paired_nll_difference`; positive favours the
            challenger.
        alpha: type-I budget for the *whole* monitoring horizon, not per look.
        min_obs: the gate cannot fire before this many observations, whatever the evidence.
        clip: increments are clipped to ``[-clip, clip]``; required for the guarantee.
            The *validity* of the bound holds for any positive ``clip``, but the *power*
            does not: Hoeffding's inequality is loose when ``clip`` is much larger than the
            actual dispersion of ``d``, so an over-generous bound produces a gate that never
            fires. Pre-register it near the scale of ``d`` (a few times its standard
            deviation), from a design document or a disjoint warm-up — never fitted to the
            series being tested.
        target_effect: the per-period NLL gain worth switching for; sets
            ``lam = target_effect / clip**2``. Pre-register it — fitting it to the data
            you are about to test voids the bound.

    Returns:
        A :class:`SwapDecision`. The decision at index ``t`` depends only on
        ``differences[:t+1]``, which the tests assert directly.
    """
    d = np.asarray(differences, dtype=float)
    if d.ndim != 1:
        raise ValueError(f"differences must be 1-D, got shape {d.shape}")
    if d.size == 0:
        raise ValueError("differences is empty")
    if not np.isfinite(d).all():
        raise ValueError("differences contain NaN or inf")
    if not 0.0 < alpha < 1.0:
        raise ValueError(f"alpha must be in (0, 1), got {alpha}")
    if min_obs < 1:
        raise ValueError(f"min_obs must be >= 1, got {min_obs}")
    if not clip > 0.0:
        raise ValueError(f"clip must be positive, got {clip}")
    if not target_effect > 0.0:
        raise ValueError(f"target_effect must be positive, got {target_effect}")

    clipped = np.clip(d, -clip, clip)
    n_clipped = int(np.sum(clipped != d))
    lam = target_effect / clip**2

    steps = np.arange(1, d.size + 1, dtype=float)
    log_e = lam * np.cumsum(clipped) - steps * lam**2 * clip**2 / 2.0
    e_values = np.exp(log_e)

    threshold = 1.0 / alpha
    eligible = np.zeros(d.size, dtype=bool)
    eligible[min_obs - 1 :] = True
    crossed = np.flatnonzero(eligible & (e_values >= threshold))
    stopped_at = int(crossed[0]) if crossed.size else None
    upto = d.size if stopped_at is None else stopped_at + 1

    return SwapDecision(
        swap=stopped_at is not None,
        stopped_at=stopped_at,
        e_values=e_values,
        max_e_value=float(e_values[:upto].max()),
        threshold=threshold,
        n_obs=d.size,
        n_clipped=n_clipped,
        clip=float(clip),
        lam=float(lam),
        min_obs=min_obs,
    )
