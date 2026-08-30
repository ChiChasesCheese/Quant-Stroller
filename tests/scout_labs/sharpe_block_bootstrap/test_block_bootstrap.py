"""Correctness proofs for the qs-z5bn block-bootstrap spike.

**Every number in this file is synthetic** — iid Gaussian draws and AR(1) paths we
generated ourselves. Nothing here is a Sharpe on a real strategy, nothing is a verdict, and
no ledger row is written. What is proved is that the resamplers do what their definitions
say and that the intervals reproduce the closed forms they must reproduce (Lo's iid standard
error; the AR(1) long-run-variance inflation factor).
"""

from __future__ import annotations

import numpy as np
import pytest

from research.scout_labs.sharpe_block_bootstrap.block_bootstrap import (
    bootstrap_statistic,
    heuristic_block_length,
    moving_block_indices,
    sharpe_ratio,
    sharpe_standard_error_lo,
    stationary_bootstrap_indices,
)


def _ar1(rng: np.random.Generator, n_obs: int, phi: float, burn: int = 500) -> np.ndarray:
    """Synthetic AR(1) path with unit innovation variance."""
    eps = rng.standard_normal(n_obs + burn)
    out = np.zeros(n_obs + burn)
    for t in range(1, n_obs + burn):
        out[t] = phi * out[t - 1] + eps[t]
    return out[burn:]


# ------------------------------------------------------------------ the statistic


def test_sharpe_ratio_matches_definition_and_annualisation() -> None:
    x = np.array([0.01, -0.02, 0.03, 0.0, 0.015])
    expected = x.mean() / x.std(ddof=1)
    assert sharpe_ratio(x) == pytest.approx(expected)
    assert sharpe_ratio(x, periods_per_year=252) == pytest.approx(expected * np.sqrt(252))


def test_sharpe_ratio_refuses_degenerate_input() -> None:
    with pytest.raises(ValueError, match="at least 2"):
        sharpe_ratio(np.array([0.01]))
    with pytest.raises(ValueError, match="zero-variance"):
        sharpe_ratio(np.array([0.01, 0.01, 0.01]))
    with pytest.raises(ValueError, match="NaN"):
        sharpe_ratio(np.array([0.01, np.nan, 0.02]))
    with pytest.raises(ValueError, match="1-D"):
        sharpe_ratio(np.zeros((3, 2)))


# ------------------------------------------------------------------ resamplers


@pytest.mark.parametrize("block_length", [1, 5, 37])
def test_moving_block_indices_are_in_range_and_locally_ordered(block_length: int) -> None:
    rng = np.random.default_rng(0)
    n_obs = 200
    idx = moving_block_indices(n_obs, block_length, 50, rng)
    assert idx.shape == (50, n_obs)
    assert idx.min() >= 0 and idx.max() < n_obs
    # inside a block the original order is preserved: steps of +1 except at block joins
    steps = np.diff(idx, axis=1)
    joins_per_row = int(np.ceil(n_obs / block_length)) - 1
    assert (steps != 1).sum(axis=1).max() <= joins_per_row


def test_moving_block_with_length_one_is_the_iid_bootstrap() -> None:
    rng = np.random.default_rng(1)
    idx = moving_block_indices(50, 1, 200, rng)
    counts = np.bincount(idx.ravel(), minlength=50)
    assert counts.min() > 0  # every index reachable
    assert abs(counts.mean() - 200) < 1e-9


def test_moving_block_rejects_bad_arguments() -> None:
    rng = np.random.default_rng(0)
    with pytest.raises(ValueError, match="at least 2"):
        moving_block_indices(1, 1, 10, rng)
    with pytest.raises(ValueError, match="block_length must be in"):
        moving_block_indices(10, 11, 10, rng)
    with pytest.raises(ValueError, match="n_boot must be positive"):
        moving_block_indices(10, 2, 0, rng)


def test_stationary_bootstrap_run_lengths_are_geometric_with_the_asked_mean() -> None:
    """Known answer: mean run length equals the requested block length."""
    rng = np.random.default_rng(0)
    n_obs, mean_block = 1000, 20.0
    idx = stationary_bootstrap_indices(n_obs, mean_block, 200, rng)
    joins = int((np.diff(idx, axis=1) % n_obs != 1).sum()) + idx.shape[0]
    assert idx.size / joins == pytest.approx(mean_block, rel=0.08)


def test_stationary_bootstrap_wraps_circularly() -> None:
    rng = np.random.default_rng(2)
    n_obs = 40
    idx = stationary_bootstrap_indices(n_obs, 30.0, 300, rng)
    wraps = ((idx[:, :-1] == n_obs - 1) & (idx[:, 1:] == 0)).sum()
    assert wraps > 0  # long blocks in a short series must have wrapped


def test_heuristic_block_length_is_the_cube_root_rule() -> None:
    assert heuristic_block_length(1000) == 10
    assert heuristic_block_length(250) == 7
    assert heuristic_block_length(2) == 2
    with pytest.raises(ValueError, match="at least 2"):
        heuristic_block_length(1)


# ------------------------------------------------------------------ closed-form oracles


def test_iid_bootstrap_standard_error_matches_lo_closed_form_synthetic_only() -> None:
    """Known answer: with b = 1 the bootstrap SE must reproduce sqrt((1 + SR^2/2)/n)."""
    rng = np.random.default_rng(0)
    n_obs = 2000
    x = rng.standard_normal(n_obs) * 0.01 + 0.0005
    res = bootstrap_statistic(x, sharpe_ratio, block_length=1, n_boot=2000, seed=1)
    analytic = sharpe_standard_error_lo(res.point, n_obs)
    assert res.standard_error == pytest.approx(analytic, rel=0.06)


def test_block_bootstrap_inflates_the_interval_under_ar1_dependence_synthetic_only() -> None:
    """Known answer: for an AR(1), the long-run variance factor is (1+phi)/(1-phi).

    The moving-block SE should approach ``sqrt((1+phi)/(1-phi))`` times the (wrong) iid SE.
    Finite block length biases the estimate down, so the assertion is a band around the
    theoretical ratio, not equality — and the *direction* (wider than iid) is exact.
    """
    rng = np.random.default_rng(3)
    phi, n_obs = 0.5, 2000
    x = _ar1(rng, n_obs, phi) * 0.01
    iid = bootstrap_statistic(x, sharpe_ratio, block_length=1, n_boot=800, seed=1)
    block = bootstrap_statistic(x, sharpe_ratio, block_length=40, n_boot=800, seed=1)
    stationary = bootstrap_statistic(
        x, sharpe_ratio, scheme="stationary", block_length=40, n_boot=800, seed=1
    )

    target = float(np.sqrt((1.0 + phi) / (1.0 - phi)))
    assert block.standard_error > iid.standard_error
    assert stationary.standard_error > iid.standard_error
    assert 0.75 * target < block.standard_error / iid.standard_error < 1.25 * target


def test_iid_bootstrap_of_the_mean_matches_the_analytic_standard_error_synthetic_only() -> None:
    """Second oracle on a statistic with an exact SE: sd/sqrt(n)."""
    rng = np.random.default_rng(4)
    n_obs = 1500
    x = rng.standard_normal(n_obs) * 2.0
    res = bootstrap_statistic(x, lambda v: float(v.mean()), block_length=1, n_boot=1500, seed=7)
    assert res.standard_error == pytest.approx(x.std(ddof=1) / np.sqrt(n_obs), rel=0.06)


# ------------------------------------------------------------------ interval behaviour


def test_percentile_interval_covers_the_true_sharpe_at_about_the_nominal_rate() -> None:
    """Monte Carlo on synthetic iid normals whose true Sharpe we chose ourselves.

    Percentile intervals are only first-order accurate, so nominal 90% is expected to land
    a little low; the band pins that it is close and not, say, 60%.
    """
    rng = np.random.default_rng(0)
    true_sharpe, n_obs, replications = 0.05, 250, 250
    hits = 0
    for i in range(replications):
        x = rng.standard_normal(n_obs) + true_sharpe
        res = bootstrap_statistic(x, sharpe_ratio, block_length=1, n_boot=299, alpha=0.10, seed=i)
        hits += int(res.low <= true_sharpe <= res.high)
    coverage = hits / replications
    assert 0.82 <= coverage <= 0.96


def test_basic_interval_is_the_reflection_of_the_percentile_interval() -> None:
    rng = np.random.default_rng(5)
    x = rng.standard_normal(400) * 0.01 + 0.001
    pct = bootstrap_statistic(x, sharpe_ratio, block_length=1, n_boot=500, seed=11)
    basic = bootstrap_statistic(x, sharpe_ratio, block_length=1, n_boot=500, seed=11, kind="basic")
    assert basic.point == pct.point
    assert basic.low == pytest.approx(2.0 * pct.point - pct.high)
    assert basic.high == pytest.approx(2.0 * pct.point - pct.low)


def test_bias_corrected_interval_is_ordered_and_near_percentile_when_unbiased() -> None:
    rng = np.random.default_rng(6)
    x = rng.standard_normal(800) * 0.01
    pct = bootstrap_statistic(x, sharpe_ratio, block_length=1, n_boot=1200, seed=3)
    bc = bootstrap_statistic(x, sharpe_ratio, block_length=1, n_boot=1200, seed=3, kind="bc")
    assert bc.low < bc.high
    assert abs(bc.low - pct.low) < 0.5 * pct.width
    assert abs(bc.high - pct.high) < 0.5 * pct.width


def test_intervals_are_deterministic_in_the_seed_and_move_without_it() -> None:
    rng = np.random.default_rng(8)
    x = rng.standard_normal(300) * 0.01
    a = bootstrap_statistic(x, sharpe_ratio, block_length=5, n_boot=200, seed=42)
    b = bootstrap_statistic(x, sharpe_ratio, block_length=5, n_boot=200, seed=42)
    c = bootstrap_statistic(x, sharpe_ratio, block_length=5, n_boot=200, seed=43)
    assert (a.low, a.high) == (b.low, b.high)
    assert (a.low, a.high) != (c.low, c.high)


def test_bootstrap_uses_only_the_sample_it_is_given_no_lookahead() -> None:
    """The estimate on a prefix cannot move when future observations are appended."""
    rng = np.random.default_rng(9)
    x = rng.standard_normal(600) * 0.01
    tail = np.concatenate([x[:300], x[300:] * 100.0])
    a = bootstrap_statistic(x[:300], sharpe_ratio, block_length=6, n_boot=200, seed=1)
    b = bootstrap_statistic(tail[:300], sharpe_ratio, block_length=6, n_boot=200, seed=1)
    assert (a.point, a.low, a.high) == (b.point, b.low, b.high)


def test_driver_rejects_bad_arguments() -> None:
    x = np.random.default_rng(0).standard_normal(100)
    with pytest.raises(ValueError, match="alpha must be in"):
        bootstrap_statistic(x, sharpe_ratio, alpha=1.5)
    with pytest.raises(ValueError, match="unknown scheme"):
        bootstrap_statistic(x, sharpe_ratio, scheme="bogus")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="unknown interval kind"):
        bootstrap_statistic(x, sharpe_ratio, kind="bogus")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="callable"):
        bootstrap_statistic(x, 3)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="NaN"):
        bootstrap_statistic(np.array([0.1, np.nan, 0.2]), sharpe_ratio)
    with pytest.raises(ValueError, match="1-D"):
        bootstrap_statistic(np.zeros((4, 2)), sharpe_ratio)


def test_degenerate_resamples_are_dropped_not_faked() -> None:
    """A resample that cannot produce the statistic must not be silently imputed.

    A flat series makes every resample zero-variance, so the Sharpe is undefined on all of
    them. The driver must say so, not return a fabricated interval around a nan.
    """
    x = np.zeros(5)
    with pytest.raises(ValueError, match="produced a finite statistic"):
        bootstrap_statistic(x, sharpe_ratio, block_length=1, n_boot=100, seed=0)
