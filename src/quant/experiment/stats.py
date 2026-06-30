"""Probabilistic / Deflated Sharpe (Bailey & López de Prado)."""

from __future__ import annotations

import numpy as np
from scipy.optimize import brentq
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


def minimum_backtest_length(n_trials: int, sr: float, *, periods_per_year: float = 1.0) -> float:
    """Minimum backtest length (Bailey & López de Prado, "Pseudo-Mathematics…", 2014).

    Given you ran ``n_trials`` configurations and the best shows annualized Sharpe ``sr``,
    the minimum record length (in years by default) before that Sharpe stops being merely
    the *expected maximum* of ``n_trials`` null strategies. Shorter than this and an
    in-sample Sharpe of ``sr`` is exactly what overfitting ``n_trials`` looks like — even
    when the true Sharpe is zero.

    Closed form: ``minBTL = (E[max SR_N] / sr)**2`` where ``E[max SR_N]`` is the expected
    maximum annualized Sharpe of ``n_trials`` unit-std null trials (:func:`expected_max_sharpe`
    with ``trials_sr_std=1``). The third leg of the triangle: :func:`max_trials` solves for
    N, :func:`breakeven_sharpe` for SR, this one for the length T. Returns ``inf`` for a
    non-positive Sharpe (no finite record makes it non-spurious). Pass ``periods_per_year``
    to get the answer in observations (e.g. 252) instead of years.
    """
    if sr <= 0.0:
        return float("inf")
    benchmark = expected_max_sharpe(n_trials, 1.0)
    return float((benchmark / sr) ** 2 * periods_per_year)


def breakeven_sharpe(
    n_trials: int, n_obs: int, *, min_prob: float = 0.95, periods_per_year: int = 252
) -> float:
    """The raw annualized Sharpe a strategy needs to CLEAR the Deflated Sharpe gate at this
    `n_trials` / `n_obs`. The inverse of the gate: 'how much signal would it have taken?'."""
    if n_obs < 2:
        return float("inf")
    trials_sr_std = float(np.sqrt(periods_per_year / n_obs))
    benchmark = expected_max_sharpe(n_trials, trials_sr_std)
    # PSR is monotonic in sr: 0.5 at sr==benchmark, -> 1 above. Bracket and solve.
    f = lambda sr: probabilistic_sharpe_ratio(sr, n_obs, benchmark) - min_prob  # noqa: E731
    return float(brentq(f, benchmark, benchmark + 10.0))


def max_trials(
    sr: float,
    n_obs: int,
    *,
    min_prob: float = 0.95,
    periods_per_year: int = 252,
    cap: int = 100_000,
) -> int:
    """The most trials a Sharpe of `sr` can survive and still clear the gate — i.e. how much
    searching this signal can afford. 0 means it fails even one honest look."""
    if n_obs < 2:
        return 0
    trials_sr_std = float(np.sqrt(periods_per_year / n_obs))
    n = 0
    while n < cap:
        benchmark = expected_max_sharpe(n + 1, trials_sr_std)
        if probabilistic_sharpe_ratio(sr, n_obs, benchmark) < min_prob:
            return n
        n += 1
    return n
