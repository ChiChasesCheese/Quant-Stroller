"""Tests-as-spec for Lo's (2002) serial-correlation-corrected annualized Sharpe ratio.

Annualizing a Sharpe by the naive sqrt(periods) assumes i.i.d. returns. Lo ("The Statistics of
Sharpe Ratios") showed that with autocorrelation the correct factor is
eta(q) = q / sqrt(q + 2*sum_{k=1}^{q-1} (q-k) rho_k). A positively-autocorrelated strategy's
true annualized Sharpe is *lower* than the naive number — a classic way backtests overstate
themselves. eta(q) reduces to sqrt(q) for i.i.d. returns.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from quant.experiment.stats import lo_annualized_sharpe, sharpe_annualization_factor


def _ar1(rho: float, n: int = 60000, seed: int = 0) -> pd.Series:
    rng = np.random.default_rng(seed)
    e = rng.normal(0.0, 1.0, n)
    x = np.empty(n)
    x[0] = 0.0
    for t in range(1, n):
        x[t] = rho * x[t - 1] + e[t]
    return pd.Series(x + 0.01)  # small positive mean so the Sharpe is non-trivial


def test_iid_factor_is_sqrt_q() -> None:
    # estimating q-1 autocorrelations injects sampling noise that grows with q, so this needs a
    # long sample and a tolerance that reflects it (the factor is unbiased, just noisy for big q)
    rng = np.random.default_rng(1)
    iid = pd.Series(rng.normal(0.001, 0.01, 200000))
    for q in (12, 52, 252):
        assert abs(sharpe_annualization_factor(iid, q) - math.sqrt(q)) / math.sqrt(q) < 0.05


def test_positive_autocorrelation_lowers_the_factor() -> None:
    # a trending/persistent strategy overstates its annualized Sharpe -> eta < sqrt(q)
    assert sharpe_annualization_factor(_ar1(0.3), 12) < math.sqrt(12)


def test_negative_autocorrelation_raises_the_factor() -> None:
    # mean-reverting returns -> the q-period variance is *below* q*single, so eta > sqrt(q)
    assert sharpe_annualization_factor(_ar1(-0.3), 12) > math.sqrt(12)


def test_q_one_is_no_annualization() -> None:
    assert abs(sharpe_annualization_factor(_ar1(0.3), 1) - 1.0) < 1e-12


def test_annualized_sharpe_is_periodic_times_factor() -> None:
    x = _ar1(0.2)
    periodic = float(x.mean() / x.std(ddof=1))
    eta = sharpe_annualization_factor(x, 12)
    assert abs(lo_annualized_sharpe(x, 12) - periodic * eta) < 1e-9


def test_iid_annualized_matches_the_naive_rule() -> None:
    rng = np.random.default_rng(2)
    iid = pd.Series(rng.normal(0.001, 0.01, 200000))
    periodic = float(iid.mean() / iid.std(ddof=1))
    assert (
        abs(lo_annualized_sharpe(iid, 252) - periodic * math.sqrt(252))
        / (abs(periodic) * math.sqrt(252))
        < 0.05
    )


def test_constant_returns_are_nan() -> None:
    flat = pd.Series([0.01] * 100)
    assert math.isnan(lo_annualized_sharpe(flat, 12))
