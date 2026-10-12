"""Correctness proofs for the qs-3c2x shadow-before-swap spike.

**Every number in this file is synthetic.** The paired-difference series below are drawn
from distributions whose mean *we set*, precisely so the gate's type-I rate and power can be
measured against a known truth. Nothing here is a Sharpe, an IC or a verdict; no model of
anything real is compared to any other.

The load-bearing test is the anytime type-I bound: the gate may be looked at every single
day over a 750-observation horizon and its false-swap rate must still sit under ``alpha``.
That is Ville's inequality, and it is the only reason "shadow until convinced" is a protocol
rather than a licence to peek.
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy import stats

from research.scout_labs.shadow_swap_gate.shadow_swap import (
    evaluate_swap,
    gaussian_nll,
    paired_nll_difference,
)

# ------------------------------------------------------------------ the loss


def test_gaussian_nll_matches_scipy_logpdf() -> None:
    """Known answer against an independent implementation."""
    rng = np.random.default_rng(0)
    y = rng.standard_normal(50)
    mu = rng.standard_normal(50)
    sigma = rng.uniform(0.5, 2.0, 50)
    assert np.allclose(gaussian_nll(y, mu, sigma), -stats.norm.logpdf(y, mu, sigma))


def test_gaussian_nll_broadcasts_a_scalar_sigma() -> None:
    y = np.array([0.5, -1.0])
    assert np.allclose(gaussian_nll(y, 0.0, 1.0), -stats.norm.logpdf(y, 0.0, 1.0))


def test_gaussian_nll_rejects_broken_forecasts() -> None:
    with pytest.raises(ValueError, match="sigma must be strictly positive"):
        gaussian_nll(np.zeros(3), np.zeros(3), np.zeros(3))
    with pytest.raises(ValueError, match="NaN or inf"):
        gaussian_nll(np.array([np.nan]), np.zeros(1), np.ones(1))


def test_paired_difference_is_exactly_zero_for_identical_models() -> None:
    rng = np.random.default_rng(1)
    y, mu, sigma = rng.standard_normal(40), rng.standard_normal(40), np.full(40, 1.3)
    assert np.allclose(paired_nll_difference(y, mu, sigma, mu, sigma), 0.0)


def test_paired_difference_favours_the_model_that_predicted_better() -> None:
    """A challenger centred on the truth must beat an incumbent that is biased."""
    y = np.array([1.0, 1.0, 1.0])
    diff = paired_nll_difference(y, np.zeros(3), np.ones(3), y, np.ones(3))
    assert np.all(diff > 0.0)
    assert diff[0] == pytest.approx(0.5)  # (1/2)[(1-0)^2 - 0^2] with sigma = 1


# ------------------------------------------------------------------ the guarantee


def test_e_process_is_a_supermartingale_under_the_null_synthetic_only() -> None:
    """E[E_T] <= 1 when the challenger is no better — the property Ville needs."""
    rng = np.random.default_rng(3)
    d = rng.standard_normal((4000, 400)) * 0.3  # mean zero: the null is exactly true
    finals = np.array([evaluate_swap(row, clip=0.2, min_obs=30).e_values[-1] for row in d])
    assert finals.mean() <= 1.0 + 3.0 * finals.std(ddof=1) / np.sqrt(finals.size)


def test_anytime_type_one_error_stays_under_alpha_over_the_whole_horizon() -> None:
    """The load-bearing check: peek every day for 750 days, still under budget.

    A fixed-sample test used this way would reject far more often than alpha. The rate is
    also asserted to be strictly positive, so this is a detector that *can* fire — a gate
    that never fires would pass a one-sided bound while proving nothing.
    """
    rng = np.random.default_rng(0)
    alpha, replications = 0.05, 2500
    d = rng.standard_normal((replications, 750)) * 0.3
    fired = np.mean([evaluate_swap(row, alpha=alpha, min_obs=30, clip=0.2).swap for row in d])
    assert 0.0 < fired <= alpha


def test_the_gate_has_power_against_a_real_improvement_synthetic_only() -> None:
    """A challenger genuinely better by 0.08 nats/period is found, and quickly."""
    rng = np.random.default_rng(5)
    d = rng.standard_normal((300, 750)) * 0.3 + 0.08
    decisions = [evaluate_swap(row, alpha=0.05, min_obs=30, clip=0.2) for row in d]
    assert np.mean([x.swap for x in decisions]) > 0.9
    stops = [x.stopped_at for x in decisions if x.stopped_at is not None]
    assert float(np.median(stops)) < 400.0


def test_identical_models_can_never_swap() -> None:
    """d == 0 makes the e-process decay monotonically: the gate cannot fire on a tie."""
    decision = evaluate_swap(np.zeros(5000), alpha=0.05, min_obs=30, clip=0.2)
    assert not decision.swap
    assert decision.stopped_at is None
    assert decision.max_e_value <= 1.0
    assert np.all(np.diff(decision.e_values) < 0.0)


def test_a_worse_challenger_never_swaps_synthetic_only() -> None:
    rng = np.random.default_rng(7)
    d = rng.standard_normal((200, 750)) * 0.3 - 0.05
    assert not any(evaluate_swap(row, alpha=0.05, min_obs=30, clip=0.2).swap for row in d)


# ------------------------------------------------------------------ protocol properties


def test_the_shadow_floor_is_never_overridden_by_strong_evidence() -> None:
    """min_obs is a floor: overwhelming evidence on day 5 still does not swap."""
    d = np.full(400, 0.25)
    early = evaluate_swap(d, alpha=0.05, min_obs=200, clip=0.25)
    assert early.stopped_at is not None
    assert early.stopped_at >= 199
    late = evaluate_swap(d[:100], alpha=0.05, min_obs=200, clip=0.25)
    assert not late.swap  # not enough shadow yet, whatever the e-value says


def test_the_decision_uses_only_the_observed_prefix_no_lookahead() -> None:
    """The stop index computed on a prefix must equal the one computed on the full series.

    Corrupting everything after the stop must not move it — an anytime gate that changed its
    mind about the past would be worthless as a live protocol.
    """
    rng = np.random.default_rng(11)
    d = rng.standard_normal(1200) * 0.3 + 0.08
    full = evaluate_swap(d, alpha=0.05, min_obs=30, clip=0.2)
    assert full.stopped_at is not None

    prefix = evaluate_swap(d[: full.stopped_at + 1], alpha=0.05, min_obs=30, clip=0.2)
    assert prefix.stopped_at == full.stopped_at

    tampered = d.copy()
    tampered[full.stopped_at + 1 :] = -10.0
    assert evaluate_swap(tampered, alpha=0.05, min_obs=30, clip=0.2).stopped_at == full.stopped_at


def test_clipping_is_applied_and_counted_so_an_outlier_cannot_buy_a_swap() -> None:
    d = np.concatenate([np.zeros(199), np.array([1000.0])])
    decision = evaluate_swap(d, alpha=0.05, min_obs=30, clip=0.25)
    assert decision.n_clipped == 1
    assert decision.clip == 0.25
    # a single clipped observation is worth lam*clip in log-space, nowhere near log(20)
    assert not decision.swap


def test_the_tilt_is_derived_from_the_declared_target_effect() -> None:
    decision = evaluate_swap(np.zeros(50), clip=0.5, target_effect=0.05, min_obs=10)
    assert decision.lam == pytest.approx(0.05 / 0.25)
    assert decision.threshold == pytest.approx(20.0)


def test_the_e_process_path_is_deterministic_and_fully_reported() -> None:
    rng = np.random.default_rng(13)
    d = rng.standard_normal(300) * 0.3
    a = evaluate_swap(d, clip=0.2, min_obs=30)
    b = evaluate_swap(d, clip=0.2, min_obs=30)
    assert np.array_equal(a.e_values, b.e_values)
    assert a.e_values.size == a.n_obs == 300


def test_evaluate_swap_rejects_bad_configuration() -> None:
    d = np.zeros(50)
    with pytest.raises(ValueError, match="differences is empty"):
        evaluate_swap(np.array([]))
    with pytest.raises(ValueError, match="1-D"):
        evaluate_swap(np.zeros((3, 3)))
    with pytest.raises(ValueError, match="NaN or inf"):
        evaluate_swap(np.array([0.1, np.nan]))
    with pytest.raises(ValueError, match="alpha must be in"):
        evaluate_swap(d, alpha=0.0)
    with pytest.raises(ValueError, match="min_obs must be >= 1"):
        evaluate_swap(d, min_obs=0)
    with pytest.raises(ValueError, match="clip must be positive"):
        evaluate_swap(d, clip=0.0)
    with pytest.raises(ValueError, match="target_effect must be positive"):
        evaluate_swap(d, target_effect=0.0)
