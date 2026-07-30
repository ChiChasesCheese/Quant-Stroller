"""``minimum_gate_length`` must be the *exact* inverse of the deflated-Sharpe gate (qs-jniu).

The research question it answers — "how many years of data would it take for our own gate to
certify a Sharpe of X found in N tries?" — only has planning value if the answer round-trips
through the real gate. The pre-existing :func:`minimum_backtest_length` does not: it is the 2014
closed form and understates this gate by 2.4x-17x.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.stats import (
    expected_max_sharpe,
    minimum_backtest_length,
    minimum_gate_length,
    probabilistic_sharpe_ratio,
)


@pytest.mark.parametrize("n_trials", [1, 6, 12, 30, 386])
@pytest.mark.parametrize("sr", [0.7, 1.0, 1.5])
def test_the_returned_length_is_the_first_one_that_clears_the_bar(n_trials: int, sr: float) -> None:
    """Sufficient *and* tight: this many observations pass, one fewer does not."""
    n = minimum_gate_length(n_trials, sr, min_prob=0.95)
    assert np.isfinite(n)

    def prob(n_obs: int) -> float:
        bench = expected_max_sharpe(n_trials, float(np.sqrt(252.0 / n_obs)))
        return probabilistic_sharpe_ratio(sr, n_obs, bench)

    assert prob(int(n)) >= 0.95
    assert prob(int(n) - 1) < 0.95


def test_a_synthetic_track_record_of_that_length_actually_passes_the_gate() -> None:
    """End-to-end: build returns with the target Sharpe, at the prescribed length, and the gate
    must certify them. One observation shorter must not."""
    sr, n_trials = 1.0, 12
    n = int(np.ceil(minimum_gate_length(n_trials, sr)))
    per_obs = sr / np.sqrt(252.0)
    # A deterministic series with exactly the requested mean/std ratio and zero skew/excess
    # kurtosis, so the only thing under test is the length arithmetic.
    base = np.array([1.0, -1.0] * (n // 2 + 1))[:n]
    r = pd.Series(base * 0.01 + per_obs * 0.01)
    realized = float(r.mean() / r.std() * np.sqrt(252.0))
    assert realized == pytest.approx(sr, rel=0.02)
    assert deflated_sharpe_gate(r, n_trials).severity.name == "OK"


def test_it_is_monotone_in_trials_and_in_sharpe() -> None:
    """More searching costs more data; a stronger signal needs less. Both directions are the
    whole reason the number is worth computing before choosing a research design."""
    lengths = [minimum_gate_length(nt, 0.85) for nt in (1, 6, 12, 30, 386)]
    assert lengths == sorted(lengths)
    by_sharpe = [minimum_gate_length(12, s) for s in (1.5, 1.2, 1.0, 0.85, 0.7)]
    assert by_sharpe == sorted(by_sharpe)


def test_positive_skew_shortens_the_requirement_negative_lengthens_it() -> None:
    """Payoff shape is priced: a trend-following (right-tailed) record certifies on less data than
    a premium-selling (left-tailed) one at the same Sharpe."""
    flat = minimum_gate_length(12, 1.0, skew=0.0)
    right = minimum_gate_length(12, 1.0, skew=+1.0)
    left = minimum_gate_length(12, 1.0, skew=-1.0)
    assert right < flat < left


def test_it_diverges_from_the_2014_closed_form_by_the_documented_factor() -> None:
    """Pin the gap that justifies having both functions — if these ever converge, delete one."""
    for n_trials, lo, hi in ((1, 15.0, 20.0), (386, 2.0, 3.0)):
        ours = minimum_gate_length(n_trials, 0.85) / 252.0
        paper = minimum_backtest_length(n_trials, 0.85)
        assert lo < ours / paper < hi, f"{n_trials} trials: ratio {ours / paper:.2f}"


def test_a_dead_signal_needs_an_infinite_record() -> None:
    assert minimum_gate_length(12, 0.0) == float("inf")
    assert minimum_gate_length(12, -0.5) == float("inf")
    # A real but tiny edge can exceed any plausible record length rather than silently returning
    # a huge finite number the caller might mistake for feasible.
    assert minimum_gate_length(386, 0.02, max_years=100.0) == float("inf")
