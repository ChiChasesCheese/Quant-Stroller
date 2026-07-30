"""The Probabilistic Sharpe must be calibrated on the caller's bar calendar (qs-psrppy).

``probabilistic_sharpe_ratio`` is built on the *per-observation* Sharpe, so it has to de-annualize
by the same ``periods_per_year`` that annualized its inputs. It used to hardcode 252, which is
correct for daily bars and wrong for every other cadence: the whole ``z`` statistic was rescaled by
``sqrt(ppy_true / 252)``, so at 1-minute bars the deflated-Sharpe gate degenerated into "is the
Sharpe a hair above the benchmark?" — the multiple-testing haircut silently stopped binding.

Two properties are pinned here:

1. **cadence invariance** — one return stream, described on any calendar, gets one probability;
2. **daily is untouched** — 252 was the hardcoded value, so every historical daily verdict in the
   ledger is bit-identical after the fix (the death map does not move).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.stats import (
    breakeven_sharpe,
    expected_max_sharpe,
    minimum_track_record_length,
    probabilistic_sharpe_ratio,
)

# (name, periods_per_year) — daily, hourly-ish, 5-minute, 1-minute US equity cadences.
CADENCES = [("daily", 252), ("hourly", 252 * 7), ("5min", 252 * 78), ("1min", 252 * 390)]


@pytest.mark.parametrize("per_obs_sr", [0.005, 0.02, 0.05])
def test_psr_is_invariant_to_the_annualization_calendar(per_obs_sr: float) -> None:
    """Same per-observation evidence => same probability, whatever calendar describes it.

    The per-observation Sharpe and the sample size are the whole of the statistical evidence.
    Annualizing by 252 or by 98280 is a change of units, not a change of evidence, so the gate's
    probability may not move.
    """
    n_obs = 20_000
    per_obs_bench = per_obs_sr / 2.0
    probs = {
        name: probabilistic_sharpe_ratio(
            per_obs_sr * np.sqrt(ppy),
            n_obs,
            per_obs_bench * np.sqrt(ppy),
            periods_per_year=ppy,
        )
        for name, ppy in CADENCES
    }
    reference = probs["daily"]
    for name, prob in probs.items():
        assert prob == pytest.approx(reference, abs=1e-12), f"{name} disagreed with daily: {probs}"


def test_gate_keeps_its_calibration_at_intraday_cadence() -> None:
    """A Sharpe 10% above the expected-max benchmark is a coin flip, not a certainty.

    This is the defect in one assertion: with the hardcoded 252 the same 1.1x-benchmark candidate
    scored 0.5625 on daily bars but 0.9990 on 1-minute bars — the intraday gate certified what the
    daily gate called marginal. Calibrated, both sit just above 0.5.
    """
    probs = []
    for _name, ppy in CADENCES:
        n_obs = 20_000
        null_std = float(np.sqrt(ppy / n_obs))
        bench = expected_max_sharpe(10, null_std)
        probs.append(probabilistic_sharpe_ratio(bench * 1.1, n_obs, bench, periods_per_year=ppy))
    assert all(p == pytest.approx(probs[0], abs=1e-12) for p in probs)
    assert 0.5 < probs[0] < 0.7, f"a 1.1x-benchmark Sharpe should be marginal, got {probs[0]}"


def test_daily_behaviour_is_bit_identical_to_the_hardcoded_252() -> None:
    """Regression: the fix may not move a single daily number in the existing ledger."""
    rng = np.random.default_rng(11)
    r = pd.Series(rng.normal(0.0004, 0.01, 5_040))

    for n_trials in (1, 2, 12, 386):
        gate = deflated_sharpe_gate(r, n_trials, periods_per_year=252)
        legacy_sr = float(r.mean() / r.std() * np.sqrt(252))
        legacy_null_std = float(np.sqrt(252 / len(r)))
        legacy_bench = expected_max_sharpe(n_trials, legacy_null_std)
        # The pre-fix arithmetic, spelled out with the literal 252 the old code carried.
        srp, bp = legacy_sr / np.sqrt(252), legacy_bench / np.sqrt(252)
        skew, kurt = float(r.skew()), float(r.kurt() + 3.0)
        denom = np.sqrt(1.0 - skew * srp + (kurt - 1.0) / 4.0 * srp**2)
        from scipy.stats import norm

        legacy_prob = float(norm.cdf((srp - bp) * np.sqrt(len(r) - 1) / denom))
        assert gate.detail["prob"] == pytest.approx(legacy_prob, abs=0.0)


def test_breakeven_sharpe_is_self_consistent_at_every_cadence() -> None:
    """``breakeven_sharpe`` sized its trials benchmark on ``periods_per_year`` but scored it with a
    hardcoded 252 — internally contradictory. The number it returns must actually clear the gate."""
    for _name, ppy in CADENCES:
        n_obs = 20_000
        sr = breakeven_sharpe(12, n_obs, min_prob=0.95, periods_per_year=ppy)
        assert np.isfinite(sr)
        null_std = float(np.sqrt(ppy / n_obs))
        bench = expected_max_sharpe(12, null_std)
        prob = probabilistic_sharpe_ratio(sr, n_obs, bench, periods_per_year=ppy)
        assert prob == pytest.approx(0.95, abs=1e-6)


def test_minimum_track_record_length_inverts_psr_on_any_calendar() -> None:
    """MTRL is the PSR inverted for sample length; plugging it back in must return ``prob``."""
    for _name, ppy in CADENCES:
        sr = 0.02 * np.sqrt(ppy)  # a fixed per-observation edge, annualized on this calendar
        n = minimum_track_record_length(sr, 0.0, prob=0.95, periods_per_year=ppy)
        assert np.isfinite(n)
        assert probabilistic_sharpe_ratio(sr, round(n), 0.0, periods_per_year=ppy) == (
            pytest.approx(0.95, abs=1e-3)
        )
