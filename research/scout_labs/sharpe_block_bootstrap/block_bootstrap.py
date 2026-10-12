"""Block bootstrap confidence intervals for Sharpe (and any other path statistic).

Isolated spike for scout ticket **qs-z5bn**. Nothing here is wired into ``src/quant``.

The gap the ticket names
------------------------
``quant.experiment.gates`` prices multiple testing with *closed-form* deflated / probabilistic
Sharpe. Closed forms assume iid-ish returns and give a point verdict; they do not hand the
reader an interval, and they degrade quietly when returns are autocorrelated (overlapping
positions, slow-turnover books, vol targeting). A distribution-free block bootstrap gives
an honest interval that widens by itself when the series is dependent — which is the whole
point of a honest-gating repo.

What this module is
-------------------
Two resampling schemes, three interval kinds, and one generic driver:

* **Moving-block bootstrap** (Künsch 1989): draw ``ceil(n / b)`` overlapping blocks of fixed
  length ``b`` uniformly from the ``n - b + 1`` available, concatenate, truncate to ``n``.
* **Stationary bootstrap** (Politis & Romano 1994): same idea with *geometric* block lengths
  of mean ``b`` and circular wrap-around, which keeps the resampled series stationary.
* Intervals: ``percentile``, ``basic`` (reverse percentile), ``bc`` (bias-corrected).

``b = 1`` reduces the moving-block scheme to the ordinary iid bootstrap, which is how the
tests pin the machinery against the closed-form Lo (2002) standard error.

Scope and honesty
-----------------
This computes *uncertainty*, never a verdict. It is deliberately not connected to the ledger
and charges no ``n_trials``. Every number produced by the test-suite is synthetic.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt

__all__ = [
    "BootstrapResult",
    "IntervalKind",
    "Scheme",
    "bootstrap_statistic",
    "heuristic_block_length",
    "moving_block_indices",
    "sharpe_ratio",
    "sharpe_standard_error_lo",
    "stationary_bootstrap_indices",
]

_F = npt.NDArray[np.float64]
_I = npt.NDArray[np.intp]

Scheme = Literal["moving_block", "stationary"]
IntervalKind = Literal["percentile", "basic", "bc"]


@dataclass(frozen=True)
class BootstrapResult:
    """A bootstrap run, with enough detail that a reader can re-derive the interval.

    Attributes:
        point: the statistic on the observed sample.
        replicates: the statistic on each resample, shape ``(n_boot,)``.
        low: lower interval endpoint.
        high: upper interval endpoint.
        alpha: two-sided level; the interval is nominally ``1 - alpha``.
        scheme: which resampler produced it.
        block_length: fixed (moving-block) or mean (stationary) block length used.
        kind: which interval construction was read off the replicates.
    """

    point: float
    replicates: _F
    low: float
    high: float
    alpha: float
    scheme: Scheme
    block_length: int
    kind: IntervalKind

    @property
    def standard_error(self) -> float:
        """Bootstrap standard error — the spread of the replicates."""
        return float(np.std(self.replicates, ddof=1))

    @property
    def width(self) -> float:
        return self.high - self.low


# ------------------------------------------------------------------ statistics


def sharpe_ratio(returns: _F, *, periods_per_year: int = 1) -> float:
    """Sample Sharpe ``mean / std`` (ddof=1), scaled by ``sqrt(periods_per_year)``.

    Raises on fewer than 2 observations or a degenerate (zero-variance) series rather than
    returning ``inf`` / ``nan`` — a silent non-finite Sharpe is how a broken series becomes
    a headline number.
    """
    arr = np.asarray(returns, dtype=float)
    if arr.ndim != 1:
        raise ValueError(f"returns must be 1-D, got shape {arr.shape}")
    if arr.size < 2:
        raise ValueError("need at least 2 observations")
    if not np.isfinite(arr).all():
        raise ValueError("returns contains NaN/inf — clean upstream, never silently here")
    sd = float(arr.std(ddof=1))
    if sd <= 0.0:
        raise ValueError("zero-variance returns — Sharpe is undefined")
    return float(arr.mean() / sd * np.sqrt(periods_per_year))


def sharpe_standard_error_lo(sharpe: float, n_obs: int) -> float:
    """Lo (2002) iid asymptotic standard error of the Sharpe estimator.

    ``se = sqrt((1 + sharpe**2 / 2) / n)``. Only valid for iid returns at the same frequency
    the Sharpe was measured at — it is used here as the *oracle* the iid bootstrap must
    reproduce, not as a replacement for the bootstrap.
    """
    if n_obs < 2:
        raise ValueError("need at least 2 observations")
    return float(np.sqrt((1.0 + 0.5 * sharpe**2) / n_obs))


# ------------------------------------------------------------------ resamplers


def moving_block_indices(
    n_obs: int, block_length: int, n_boot: int, rng: np.random.Generator
) -> _I:
    """``(n_boot, n_obs)`` index matrix for the moving-block bootstrap.

    Blocks are drawn with replacement from the ``n_obs - block_length + 1`` overlapping
    windows; the concatenation is truncated to ``n_obs``. ``block_length == 1`` is the iid
    bootstrap.
    """
    if n_obs < 2:
        raise ValueError("need at least 2 observations")
    if not 1 <= block_length <= n_obs:
        raise ValueError(f"block_length must be in [1, {n_obs}], got {block_length}")
    if n_boot < 1:
        raise ValueError("n_boot must be positive")
    n_blocks = int(np.ceil(n_obs / block_length))
    starts = rng.integers(0, n_obs - block_length + 1, size=(n_boot, n_blocks))
    offsets = np.arange(block_length)
    idx = (starts[:, :, None] + offsets[None, None, :]).reshape(n_boot, -1)
    return np.asarray(idx[:, :n_obs], dtype=np.intp)


def stationary_bootstrap_indices(
    n_obs: int, block_length: float, n_boot: int, rng: np.random.Generator
) -> _I:
    """``(n_boot, n_obs)`` index matrix for the stationary (Politis-Romano) bootstrap.

    Each step either continues the current block (probability ``1 - p``) or jumps to a fresh
    uniform start (probability ``p = 1 / block_length``); indices wrap circularly, so block
    lengths are geometric with mean ``block_length`` and the resampled series is stationary.
    """
    if n_obs < 2:
        raise ValueError("need at least 2 observations")
    if not block_length >= 1.0:
        raise ValueError(f"block_length must be >= 1, got {block_length}")
    if n_boot < 1:
        raise ValueError("n_boot must be positive")
    p = 1.0 / block_length
    starts = rng.integers(0, n_obs, size=(n_boot, n_obs))
    jump = rng.random((n_boot, n_obs)) < p
    jump[:, 0] = True
    idx = np.empty((n_boot, n_obs), dtype=np.intp)
    idx[:, 0] = starts[:, 0]
    for t in range(1, n_obs):
        cont = (idx[:, t - 1] + 1) % n_obs
        idx[:, t] = np.where(jump[:, t], starts[:, t], cont)
    return idx


def heuristic_block_length(n_obs: int) -> int:
    """``ceil(n ** (1/3))`` — the rate-correct, constant-free block-length rule.

    Deliberately a *heuristic*: the constant depends on the unknown autocovariance, and the
    data-driven selector (Politis & White 2004, flat-top lag window) is exactly the piece
    ``tsbootstrap`` already ships as ``block_length="auto"``. See the spike README for why
    that is an argument for taking the dependency rather than growing this function.
    """
    if n_obs < 2:
        raise ValueError("need at least 2 observations")
    return max(1, int(np.ceil(n_obs ** (1.0 / 3.0))))


# ------------------------------------------------------------------ driver


def _interval(point: float, reps: _F, alpha: float, kind: IntervalKind) -> tuple[float, float]:
    lo_q, hi_q = 100.0 * alpha / 2.0, 100.0 * (1.0 - alpha / 2.0)
    if kind == "percentile":
        return float(np.percentile(reps, lo_q)), float(np.percentile(reps, hi_q))
    if kind == "basic":
        # reverse percentile: reflect the replicate spread around the point estimate
        return (
            float(2.0 * point - np.percentile(reps, hi_q)),
            float(2.0 * point - np.percentile(reps, lo_q)),
        )
    if kind == "bc":
        from scipy.stats import norm

        share = float(np.mean(reps < point))
        share = min(max(share, 1.0 / (2.0 * reps.size)), 1.0 - 1.0 / (2.0 * reps.size))
        z0 = float(norm.ppf(share))
        z_lo, z_hi = float(norm.ppf(alpha / 2.0)), float(norm.ppf(1.0 - alpha / 2.0))
        return (
            float(np.percentile(reps, 100.0 * norm.cdf(2.0 * z0 + z_lo))),
            float(np.percentile(reps, 100.0 * norm.cdf(2.0 * z0 + z_hi))),
        )
    raise ValueError(f"unknown interval kind {kind!r}")


def bootstrap_statistic(
    returns: _F,
    statistic: Callable[[_F], float],
    *,
    scheme: Scheme = "moving_block",
    block_length: int | None = None,
    n_boot: int = 999,
    alpha: float = 0.05,
    kind: IntervalKind = "percentile",
    seed: int | None = None,
) -> BootstrapResult:
    """Bootstrap ``statistic`` over ``returns`` and read off a ``1 - alpha`` interval.

    ``statistic`` is any callable mapping a 1-D array to a float. It is applied to the
    observed sample once (the point estimate) and to every resample. Uses only the rows it
    is handed — there is no state and no future information anywhere in the call.
    """
    arr = np.asarray(returns, dtype=float)
    if arr.ndim != 1:
        raise ValueError(f"returns must be 1-D, got shape {arr.shape}")
    if arr.size < 2:
        raise ValueError("need at least 2 observations")
    if not np.isfinite(arr).all():
        raise ValueError("returns contains NaN/inf — clean upstream, never silently here")
    if not 0.0 < alpha < 1.0:
        raise ValueError(f"alpha must be in (0, 1), got {alpha}")
    if not callable(statistic):
        raise TypeError("statistic must be callable")

    n_obs = arr.size
    b = heuristic_block_length(n_obs) if block_length is None else int(block_length)
    rng = np.random.default_rng(seed)
    if scheme == "moving_block":
        idx = moving_block_indices(n_obs, b, n_boot, rng)
    elif scheme == "stationary":
        idx = stationary_bootstrap_indices(n_obs, float(b), n_boot, rng)
    else:
        raise ValueError(f"unknown scheme {scheme!r}")

    samples = arr[idx]
    reps = np.empty(n_boot, dtype=float)
    kept = 0
    for row in samples:
        try:
            reps[kept] = float(statistic(row))
        except ValueError:
            continue  # a degenerate resample (e.g. one repeated value) is dropped, not faked
        kept += 1
    if kept < max(30, n_boot // 10):
        raise ValueError(f"only {kept}/{n_boot} resamples produced a finite statistic")
    reps = reps[:kept]

    point = float(statistic(arr))
    low, high = _interval(point, reps, alpha, kind)
    return BootstrapResult(
        point=point,
        replicates=reps,
        low=low,
        high=high,
        alpha=alpha,
        scheme=scheme,
        block_length=b,
        kind=kind,
    )
