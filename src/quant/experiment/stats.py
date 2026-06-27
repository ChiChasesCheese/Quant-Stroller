"""Probabilistic / Deflated Sharpe (Bailey & López de Prado)."""

from __future__ import annotations

import numpy as np
from scipy.stats import norm

_EULER = 0.5772156649


def probabilistic_sharpe_ratio(
    sr: float, n_obs: int, sr_benchmark: float = 0.0, skew: float = 0.0, kurt: float = 3.0
) -> float:
    """P(true Sharpe > benchmark). ``sr``/``sr_benchmark`` are annualized (252)."""
    if n_obs < 2:
        return 0.0
    srp = sr / np.sqrt(252)  # de-annualize to per-observation
    bp = sr_benchmark / np.sqrt(252)
    denom = np.sqrt(1.0 - skew * srp + (kurt - 1.0) / 4.0 * srp**2)
    z = (srp - bp) * np.sqrt(n_obs - 1) / denom
    return float(norm.cdf(z))


def expected_max_sharpe(n_trials: int, trials_sr_std: float) -> float:
    """Expected maximum annualized Sharpe under ``n_trials`` null trials."""
    n = max(int(n_trials), 2)
    a = (1 - _EULER) * norm.ppf(1 - 1.0 / n)
    b = _EULER * norm.ppf(1 - 1.0 / (n * np.e))
    return float(trials_sr_std * (a + b))
