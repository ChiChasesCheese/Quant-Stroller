"""Tests-as-spec for the Minimum Backtest Length (Bailey & López de Prado).

The third leg of the "is the edge real" triangle: given you tried ``n_trials`` configs
and the best one shows annualized Sharpe ``sr``, how many *years* of backtest do you need
before that Sharpe is not just the expected maximum of ``n_trials`` null strategies?
Complements ``max_trials`` (solve for N) and ``breakeven_sharpe`` (solve for SR).
"""

from __future__ import annotations

import math

import numpy as np

from quant.experiment.stats import (
    expected_max_sharpe,
    minimum_backtest_length,
)


def test_matches_the_closed_form_identity() -> None:
    # minBTL_years == (E[max SR over N trials, unit std] / sr)^2 by construction
    for n_trials, sr in [(10, 1.0), (100, 1.5), (7, 0.8)]:
        expected = (expected_max_sharpe(n_trials, 1.0) / sr) ** 2
        assert abs(minimum_backtest_length(n_trials, sr) - expected) < 1e-9


def test_more_trials_need_a_longer_backtest() -> None:
    # the more configs you tried, the longer the record must be to clear the same Sharpe
    short = minimum_backtest_length(10, 1.0)
    long = minimum_backtest_length(1000, 1.0)
    assert long > short


def test_a_bigger_sharpe_needs_a_shorter_backtest() -> None:
    # a genuinely strong signal proves itself faster
    weak = minimum_backtest_length(100, 0.5)
    strong = minimum_backtest_length(100, 2.0)
    assert strong < weak


def test_inverse_square_in_sharpe() -> None:
    # doubling the Sharpe quarters the required length (minBTL ~ 1/sr^2)
    base = minimum_backtest_length(100, 1.0)
    half_sr = minimum_backtest_length(100, 0.5)
    assert abs(half_sr - 4.0 * base) < 1e-6


def test_nonpositive_sharpe_is_never_credible() -> None:
    # no finite backtest makes a zero/negative Sharpe non-spurious
    assert math.isinf(minimum_backtest_length(100, 0.0))
    assert math.isinf(minimum_backtest_length(100, -1.0))


def test_single_trial_is_a_short_honest_look() -> None:
    # one honest look (n_trials=1, but floored to 2 like expected_max_sharpe) is finite & small
    val = minimum_backtest_length(1, 1.0)
    assert math.isfinite(val) and val > 0.0


def test_returns_in_years_with_an_explicit_periods_per_year() -> None:
    # periods_per_year only rescales the unit (years -> observations); default is years
    years = minimum_backtest_length(100, 1.0)
    obs = minimum_backtest_length(100, 1.0, periods_per_year=252)
    assert abs(obs - years * 252.0) < 1e-6
    assert np.isfinite(obs)
