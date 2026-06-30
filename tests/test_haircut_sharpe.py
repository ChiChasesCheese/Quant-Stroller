"""Tests-as-spec for the Harvey-Liu multiple-testing Sharpe haircut.

A different lens on multiple testing than the Deflated Sharpe (which uses the expected
*maximum* of N null trials): take the observed Sharpe's t-stat, Bonferroni-adjust its
p-value for the number of tests, and back out the Sharpe that survives. Harvey & Liu's
headline: the haircut is *nonlinear* — a strong signal keeps most of its Sharpe, a marginal
one loses nearly all of it, at the same trial count. The naive "halve it" rule is wrong.
"""

from __future__ import annotations

from quant.experiment.stats import HaircutResult, haircut_sharpe


def test_single_test_imposes_no_haircut() -> None:
    res = haircut_sharpe(1.5, n_obs=2520, n_tests=1)
    assert isinstance(res, HaircutResult)
    assert abs(res.haircut_sharpe - 1.5) < 1e-6
    assert abs(res.haircut_ratio) < 1e-6


def test_more_tests_means_a_bigger_haircut() -> None:
    few = haircut_sharpe(1.5, n_obs=2520, n_tests=10)
    many = haircut_sharpe(1.5, n_obs=2520, n_tests=100)
    assert many.haircut_sharpe < few.haircut_sharpe
    assert many.haircut_ratio > few.haircut_ratio


def test_haircut_is_nonlinear_strong_signal_survives() -> None:
    # Harvey-Liu: a high-Sharpe strategy keeps most of its Sharpe (<25% haircut for SR=2)...
    strong = haircut_sharpe(2.0, n_obs=2520, n_tests=100)
    assert strong.haircut_ratio < 0.25
    # ...while a marginal one at the same trial count is cut far harder
    marginal = haircut_sharpe(0.5, n_obs=2520, n_tests=100)
    assert marginal.haircut_ratio > strong.haircut_ratio


def test_longer_sample_survives_better() -> None:
    short = haircut_sharpe(1.0, n_obs=504, n_tests=100)  # ~2y
    long = haircut_sharpe(1.0, n_obs=5040, n_tests=100)  # ~20y
    assert long.haircut_sharpe > short.haircut_sharpe


def test_haircut_ratio_is_bounded_in_unit_interval() -> None:
    for n_tests in (1, 5, 50, 5000):
        res = haircut_sharpe(1.0, n_obs=2520, n_tests=n_tests)
        assert 0.0 <= res.haircut_ratio <= 1.0
        assert res.haircut_sharpe >= 0.0


def test_adjusted_pvalue_is_bonferroni() -> None:
    res = haircut_sharpe(1.5, n_obs=2520, n_tests=10)
    single = haircut_sharpe(1.5, n_obs=2520, n_tests=1)
    assert abs(res.adjusted_pvalue - min(10 * single.adjusted_pvalue, 1.0)) < 1e-12


def test_nonpositive_sharpe_is_fully_cut() -> None:
    res = haircut_sharpe(0.0, n_obs=2520, n_tests=10)
    assert res.haircut_ratio == 1.0
    assert res.haircut_sharpe == 0.0


def test_periods_per_year_sets_the_annualization() -> None:
    # crypto (365) vs equity (252): the same daily t-stat annualizes differently, so the
    # haircut machinery must honour the supplied calendar without crashing
    res = haircut_sharpe(1.0, n_obs=2000, n_tests=50, periods_per_year=365)
    assert 0.0 <= res.haircut_ratio <= 1.0
