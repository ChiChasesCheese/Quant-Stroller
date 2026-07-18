"""Circular block-bootstrap CI for Sharpe (qs-qst) — research report helper.

**Not a kill gate.** Closed-form Deflated Sharpe / PSR / PBO in
:mod:`quant.experiment.stats` and the ``run_experiment`` gates remain the
production SoT. This module only gives a distribution-free uncertainty band
around an observed Sharpe for honest research notes. Do **not** weld it into
production gates unless a later ticket makes that additive and explicit.

Pure numpy PoC (no ``arch`` / ``tsbootstrap`` dependency). Circular block
bootstrap preserves short-run serial dependence when ``block > 1``; ``block=1``
is the i.i.d. bootstrap.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from quant.experiment.stats import probabilistic_sharpe_ratio


@dataclass(frozen=True)
class BootstrapSharpeCI:
    """Percentile CI for annualized Sharpe from circular block bootstrap.

    Report-layer only — never a pass/fail verdict.
    """

    observed_sharpe: float
    ci_low: float
    ci_high: float
    level: float
    n_boot: int
    block: int
    n_obs: int
    periods_per_year: float

    def summary(self) -> dict[str, float | int]:
        return {
            "observed_sharpe": self.observed_sharpe,
            "ci_low": self.ci_low,
            "ci_high": self.ci_high,
            "level": self.level,
            "n_boot": self.n_boot,
            "block": self.block,
            "n_obs": self.n_obs,
            "periods_per_year": self.periods_per_year,
        }


def _annualized_sharpe(x: np.ndarray, periods_per_year: float) -> float:
    if x.size < 2:
        return float("nan")
    sd = float(np.std(x, ddof=1))
    if sd <= 0.0 or not np.isfinite(sd):
        return float("nan")
    return float(np.mean(x) / sd * np.sqrt(periods_per_year))


def bootstrap_sharpe_ci(
    returns: pd.Series | np.ndarray,
    *,
    n_boot: int = 1000,
    block: int = 1,
    seed: int = 0,
    level: float = 0.95,
    periods_per_year: float = 252.0,
) -> BootstrapSharpeCI:
    """Circular block-bootstrap percentile CI for annualized Sharpe.

    ``returns`` is a 1-d period return series. Each of ``n_boot`` paths resamples
    ``ceil(n/block)`` contiguous blocks of length ``block`` (indices wrap
    circularly), truncates to ``n``, and recomputes Sharpe. The CI is the
    central ``level`` percentile interval of that bootstrap distribution.

    Deterministic in ``seed`` (hermetic tests). Empty / constant series → NaN
    bounds. Raises ``ValueError`` when ``block < 1`` or ``level`` is outside
    ``(0, 1)``.
    """
    if block < 1:
        raise ValueError(f"block must be >= 1, got {block}")
    if not 0.0 < level < 1.0:
        raise ValueError(f"level must be in (0, 1), got {level}")

    r = np.asarray(
        returns.to_numpy(dtype=float) if isinstance(returns, pd.Series) else returns,
        dtype=float,
    )
    r = r[np.isfinite(r)]
    n = int(r.size)
    observed = _annualized_sharpe(r, periods_per_year)

    if n < 2 or not np.isfinite(observed):
        return BootstrapSharpeCI(
            observed_sharpe=float("nan") if not np.isfinite(observed) else observed,
            ci_low=float("nan"),
            ci_high=float("nan"),
            level=float(level),
            n_boot=int(n_boot),
            block=int(block),
            n_obs=n,
            periods_per_year=float(periods_per_year),
        )

    block_n = min(int(block), n)
    n_blocks = int(np.ceil(n / block_n))
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, n, size=(int(n_boot), n_blocks))
    offsets = np.arange(block_n)
    idx = (starts[:, :, None] + offsets[None, None, :]) % n
    idx = idx.reshape(int(n_boot), n_blocks * block_n)[:, :n]
    samples = r[idx]

    means = samples.mean(axis=1)
    stds = samples.std(axis=1, ddof=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        boot_sr = means / stds * np.sqrt(periods_per_year)
    boot_sr = boot_sr[np.isfinite(boot_sr)]
    if boot_sr.size == 0:
        lo = hi = float("nan")
    else:
        alpha = (1.0 - level) / 2.0
        lo = float(np.quantile(boot_sr, alpha))
        hi = float(np.quantile(boot_sr, 1.0 - alpha))

    return BootstrapSharpeCI(
        observed_sharpe=observed,
        ci_low=lo,
        ci_high=hi,
        level=float(level),
        n_boot=int(n_boot),
        block=int(block_n),
        n_obs=n,
        periods_per_year=float(periods_per_year),
    )


def note_vs_closed_form_dsr(
    returns: pd.Series | np.ndarray,
    *,
    n_boot: int = 1000,
    block: int = 1,
    seed: int = 0,
    level: float = 0.95,
    periods_per_year: float = 252.0,
    n_trials: int = 1,
    sr_benchmark: float = 0.0,
) -> dict[str, Any]:
    """Light compare: bootstrap Sharpe CI vs closed-form PSR (Bailey & LdP).

    Report-only dict — **not** a second kill gate and not wired into
    ``run_experiment``. Use when a research note wants a distribution-free band
    next to the parametric PSR already used by production DSR gating.

    ``n_trials`` is accepted for API symmetry with DSR workflows but does not
    alter the bootstrap band (multiple-testing deflation stays on the closed-form
    side).
    """
    ci = bootstrap_sharpe_ci(
        returns,
        n_boot=n_boot,
        block=block,
        seed=seed,
        level=level,
        periods_per_year=periods_per_year,
    )
    r = np.asarray(
        returns.to_numpy(dtype=float) if isinstance(returns, pd.Series) else returns,
        dtype=float,
    )
    r = r[np.isfinite(r)]
    n = int(r.size)
    skew = float(pd.Series(r).skew()) if n >= 3 else 0.0
    kurt = float(pd.Series(r).kurtosis() + 3.0) if n >= 4 else 3.0  # Pearson
    psr = (
        probabilistic_sharpe_ratio(
            ci.observed_sharpe if np.isfinite(ci.observed_sharpe) else 0.0,
            n,
            sr_benchmark=sr_benchmark,
            skew=skew,
            kurt=kurt,
        )
        if n >= 2 and np.isfinite(ci.observed_sharpe)
        else float("nan")
    )
    return {
        "disclaimer": (
            "Report helper only — not a kill gate. Closed-form DSR/PSR remain "
            "the production gate SoT; bootstrap CI is an optional uncertainty band."
        ),
        "bootstrap": ci.summary(),
        "closed_form": {
            "psr": psr,
            "sr_benchmark": float(sr_benchmark),
            "n_trials_context": int(n_trials),
            "skew": skew,
            "kurt": kurt,
            "note": (
                "PSR is P(true Sharpe > benchmark) under a closed-form asymptotic "
                "approx; the bootstrap CI is a percentile band around the observed "
                "Sharpe under block resampling. They answer related but different "
                "questions — do not substitute one for the other as a gate. "
                "n_trials_context is informational only (DSR haircut stays closed-form)."
            ),
        },
    }
