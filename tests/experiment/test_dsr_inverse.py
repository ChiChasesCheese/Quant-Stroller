from __future__ import annotations

from quant.experiment.stats import (
    breakeven_sharpe,
    expected_max_sharpe,
    max_trials,
    probabilistic_sharpe_ratio,
)

N_OBS = 5000  # ~20y of daily data


def test_breakeven_sharpe_passes_at_exactly_min_prob() -> None:
    sr = breakeven_sharpe(n_trials=5, n_obs=N_OBS, min_prob=0.95)
    benchmark = expected_max_sharpe(5, (252 / N_OBS) ** 0.5)
    assert abs(probabilistic_sharpe_ratio(sr, N_OBS, benchmark) - 0.95) < 0.01


def test_breakeven_sharpe_rises_with_more_trials() -> None:
    # the more you search, the higher the bar to clear
    assert breakeven_sharpe(2, N_OBS) < breakeven_sharpe(5, N_OBS) < breakeven_sharpe(50, N_OBS)


def test_max_trials_roundtrips_with_breakeven() -> None:
    sr = breakeven_sharpe(n_trials=5, n_obs=N_OBS)
    # a Sharpe that exactly clears 5 trials can survive ~5 (boundary -> 4 or 5)
    assert max_trials(sr, N_OBS) in (4, 5)


def test_max_trials_small_for_weak_sharpe_large_for_strong() -> None:
    assert max_trials(0.2, N_OBS) <= 1  # a weak signal survives almost no searching
    assert max_trials(1.5, N_OBS) > 50  # a strong one survives a lot


def test_breakeven_rises_with_less_data() -> None:
    # fewer observations -> noisier Sharpe estimate -> a higher bar to clear the same trials.
    # (why a decent in-sample Sharpe on a SHORT OOS still rejects, e.g. quality_roe 0.79)
    assert breakeven_sharpe(5, 1000) > breakeven_sharpe(5, 5000)
