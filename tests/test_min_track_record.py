"""Tests-as-spec for the Minimum Track Record Length (Bailey & López de Prado).

The inversion of the Probabilistic Sharpe Ratio for *sample length*: how many observations a
track record needs before its Sharpe is statistically significant (above a benchmark) at a
chosen confidence, given the returns' skew and kurtosis. Distinct from minimum_backtest_length
(multiple-testing / trial-count driven). Verified by round-tripping through the PSR.
"""

from __future__ import annotations

import math

from quant.experiment.stats import (
    minimum_track_record_length,
    probabilistic_sharpe_ratio,
)


def test_round_trips_through_the_psr() -> None:
    # plugging MinTRL back into the PSR yields exactly the target confidence — the defining property
    for sr, prob in [(1.0, 0.95), (0.6, 0.99), (1.5, 0.90)]:
        n = minimum_track_record_length(sr, prob=prob)
        assert abs(probabilistic_sharpe_ratio(sr, n) - prob) < 1e-9


def test_sharpe_at_or_below_benchmark_is_never_significant() -> None:
    assert math.isinf(minimum_track_record_length(0.5, sr_benchmark=0.5))
    assert math.isinf(minimum_track_record_length(0.3, sr_benchmark=0.5))


def test_a_higher_sharpe_needs_a_shorter_record() -> None:
    assert minimum_track_record_length(2.0) < minimum_track_record_length(0.7)


def test_negative_skew_lengthens_the_required_record() -> None:
    # a fat left tail (negative skew) makes the Sharpe less trustworthy -> more data needed
    base = minimum_track_record_length(1.0, skew=0.0)
    left_tailed = minimum_track_record_length(1.0, skew=-1.0)
    assert left_tailed > base


def test_fatter_tails_lengthen_the_required_record() -> None:
    base = minimum_track_record_length(1.0, kurt=3.0)
    fat = minimum_track_record_length(1.0, kurt=8.0)
    assert fat > base


def test_higher_confidence_needs_a_longer_record() -> None:
    assert minimum_track_record_length(1.0, prob=0.99) > minimum_track_record_length(1.0, prob=0.90)


def test_benchmark_raises_the_required_length() -> None:
    # proving you beat a positive benchmark takes longer than proving you beat zero
    assert minimum_track_record_length(1.0, sr_benchmark=0.5) > minimum_track_record_length(1.0)
