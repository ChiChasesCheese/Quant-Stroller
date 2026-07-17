"""Tests-as-spec for honesty_report — the anti-self-deception front door.

The framework's differentiator is "won't let you fool yourself", but using it meant calling
five separate statistics by hand (as research/grinold_pipeline_e2e.py does). honesty_report runs
the battery on a return stream and returns one structured verdict: naive vs Lo-corrected
annualized Sharpe, the Probabilistic Sharpe, the required vs observed track-record length, the
Harvey-Liu haircut at the trial count, and a single `significant` boolean.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from quant.experiment.stats import (
    HonestyReport,
    honesty_report,
    lo_annualized_sharpe,
    minimum_track_record_length,
    probabilistic_sharpe_ratio,
)


def _iid(mean: float, sd: float, n: int, seed: int = 0) -> pd.Series:
    return pd.Series(np.random.default_rng(seed).normal(mean, sd, n))


def test_strong_long_record_is_significant() -> None:
    r = _iid(0.0008, 0.01, 2520)  # ~1.3 annualized Sharpe over 10 years
    rep = honesty_report(r)
    assert isinstance(rep, HonestyReport)
    assert rep.significant
    assert rep.psr > 0.95
    assert rep.required_years < rep.observed_years


def test_weak_short_record_is_not_significant() -> None:
    r = _iid(0.0001, 0.01, 504)  # ~0.16 annualized Sharpe over 2 years
    rep = honesty_report(r)
    assert not rep.significant
    assert rep.required_years > rep.observed_years


def test_fields_match_the_underlying_statistics() -> None:
    r = _iid(0.0006, 0.012, 1500, seed=3)
    rep = honesty_report(r)
    naive = float(r.mean() / r.std(ddof=1)) * math.sqrt(252)
    assert abs(rep.naive_sharpe - naive) < 1e-9
    assert abs(rep.lo_sharpe - lo_annualized_sharpe(r, 252)) < 1e-9
    assert abs(rep.psr - probabilistic_sharpe_ratio(naive, len(r))) < 1e-9
    assert abs(rep.required_years - minimum_track_record_length(naive, prob=0.95) / 252) < 1e-9


def test_multiple_testing_can_flip_a_marginal_edge() -> None:
    # a marginal-but-positive 20y record (low sampling noise) passes one honest look but a
    # brutal trial count haircuts it away
    r = _iid(0.0004, 0.01, 5040, seed=11)  # ~0.6 annualized over 20y
    one = honesty_report(r, n_trials=1)
    many = honesty_report(r, n_trials=100_000)
    assert one.surviving_sharpe > 0.0  # realized edge is positive (the test is meaningful)
    assert one.significant  # clears the bar on one honest look
    assert many.surviving_sharpe < one.surviving_sharpe
    assert many.haircut_ratio > one.haircut_ratio
    assert not many.significant  # the haircut kills it


def test_constant_series_is_a_safe_insignificant_report() -> None:
    rep = honesty_report(pd.Series([0.01] * 100))
    assert not rep.significant
    assert rep.n_obs == 100


def test_periods_per_year_sets_the_annualization() -> None:
    r = _iid(0.0006, 0.01, 1000, seed=1)
    daily = honesty_report(r, periods_per_year=252)
    crypto = honesty_report(r, periods_per_year=365)
    assert crypto.naive_sharpe > daily.naive_sharpe  # same returns, more periods per year
