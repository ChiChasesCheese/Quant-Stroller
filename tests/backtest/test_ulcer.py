"""Tests-as-spec for the Ulcer Index (Martin) — drawdown risk by depth AND duration.

max_drawdown is a single worst point; the Ulcer Index is the RMS of the whole underwater
series, sqrt(mean(dd_t^2)), so a deeper *or* longer drawdown both raise it. It is the natural
risk measure for a drawdown-stop-managed book (the pod stop-out triggers on drawdown), and the
Martin ratio (CAGR / Ulcer) is its risk-adjusted-return companion (a Calmar that uses the whole
underwater path, not just the worst point).
"""

from __future__ import annotations

import math

import pandas as pd

from quant.backtest.metrics import martin_ratio, ulcer_index


def _eq(vals: list[float]) -> pd.Series:
    return pd.Series(vals, index=pd.date_range("2020-01-01", periods=len(vals), freq="D"))


def test_monotonic_rise_has_zero_ulcer() -> None:
    assert ulcer_index(_eq([100, 101, 103, 110])) == 0.0


def test_constant_equity_has_zero_ulcer() -> None:
    assert ulcer_index(_eq([100, 100, 100])) == 0.0


def test_matches_the_hand_computed_value() -> None:
    # dd = [0, -0.2, -0.2, 0] -> mean(dd^2) = 0.02 -> sqrt = 0.141421...
    assert abs(ulcer_index(_eq([100, 80, 80, 100])) - math.sqrt(0.02)) < 1e-9


def test_deeper_drawdown_raises_the_index() -> None:
    assert ulcer_index(_eq([100, 70, 100])) > ulcer_index(_eq([100, 90, 100]))


def test_longer_drawdown_raises_the_index() -> None:
    # same 20% depth, but underwater for longer -> higher Ulcer (the duration penalty)
    assert ulcer_index(_eq([100, 80, 80, 100])) > ulcer_index(_eq([100, 80, 100]))


def test_ulcer_is_non_negative() -> None:
    assert ulcer_index(_eq([100, 80, 120, 90, 130])) >= 0.0


def test_martin_ratio_rewards_low_drawdown_growth() -> None:
    # same start/end (same CAGR), but shallower drawdowns -> higher Martin ratio
    shallow = _eq([100, 95, 102, 98, 108])
    deep = _eq([100, 70, 102, 65, 108])
    assert martin_ratio(shallow) > martin_ratio(deep)


def test_martin_ratio_is_infinite_for_drawdown_free_growth() -> None:
    # a book that never drops below its high-water mark has infinitely good drawdown-adjusted growth
    assert math.isinf(martin_ratio(_eq([100, 101, 102, 103])))


def test_martin_ratio_is_zero_for_a_flat_curve() -> None:
    assert martin_ratio(_eq([100, 100, 100])) == 0.0


def test_short_or_empty_series_are_safe() -> None:
    assert ulcer_index(_eq([100])) == 0.0
    assert ulcer_index(pd.Series(dtype=float)) == 0.0
