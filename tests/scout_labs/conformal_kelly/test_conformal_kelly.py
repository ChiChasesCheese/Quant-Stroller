"""Correctness proofs for the qs-g6ri conformal-Kelly spike.

**Every number in this file is synthetic.** Nothing here is a Sharpe, an IC or a verdict:
this container has no judgeable market data, so the spike reports no performance at all.
What is proved is that the two closed forms are implemented exactly — the finite-sample
split-conformal rank and its coverage theorem, and the Kelly argmax of the quadratic growth
proxy — and that the overlay composed from them is monotone, capped, and strictly causal.
"""

from __future__ import annotations

import numpy as np
import pytest

from research.scout_labs.conformal_kelly.conformal_kelly import (
    conformal_interval,
    conformal_kelly_fraction,
    growth_rate,
    kelly_fraction,
    rolling_conformal_halfwidths,
    split_conformal_halfwidth,
    width_scale,
)

# ------------------------------------------------------------------ the conformal half-width


def test_halfwidth_rank_is_the_finite_sample_corrected_order_statistic() -> None:
    """Known answer: rank = ceil((n+1)(1-alpha)); n=9, alpha=0.1 -> rank 9 -> the maximum."""
    res = np.array([0.1, 0.9, 0.4, 0.2, 0.7, 0.3, 0.5, 0.8, 0.6])
    assert split_conformal_halfwidth(res, 0.10) == pytest.approx(0.9)
    # rank = ceil(10 * 0.8) = 8 -> the 8th smallest
    assert split_conformal_halfwidth(res, 0.20) == pytest.approx(0.8)
    # rank = ceil(10 * 0.5) = 5 -> the median
    assert split_conformal_halfwidth(res, 0.50) == pytest.approx(0.5)


def test_halfwidth_is_infinite_when_the_level_is_unattainable() -> None:
    """n=9 at alpha=0.05 needs rank 10 > n: the honest answer is an infinite interval."""
    res = np.arange(1.0, 10.0)
    assert split_conformal_halfwidth(res, 0.05) == float("inf")
    # ... and an infinite half-width must map to the smallest allowed position, not a cap
    assert width_scale(float("inf"), 1.0, floor=0.0, cap=1.0) == 0.0
    assert width_scale(float("inf"), 1.0, floor=0.25, cap=1.0) == 0.25


def test_halfwidth_uses_absolute_residuals_and_ignores_sign() -> None:
    res = np.array([-0.9, 0.2, -0.4, 0.6])
    assert split_conformal_halfwidth(res, 0.5) == split_conformal_halfwidth(np.abs(res), 0.5)


def test_split_conformal_marginal_coverage_meets_the_guarantee_synthetic_only() -> None:
    """The theorem itself, on exchangeable synthetic draws: coverage >= 1 - alpha.

    A fresh iid sample is split into calibration and one test point; the interval is built
    from the calibration residuals alone. The guarantee is finite-sample and distribution
    free, so it must hold at these small n — 4000 replications, three levels.
    """
    rng = np.random.default_rng(20260830)
    n_calib, replications = 40, 4000
    for alpha in (0.10, 0.25, 0.50):
        draws = rng.standard_normal((replications, n_calib + 1))
        halfwidths = np.array([split_conformal_halfwidth(row[:n_calib], alpha) for row in draws])
        covered = np.abs(draws[:, -1]) <= halfwidths
        coverage = float(covered.mean())
        assert coverage >= 1.0 - alpha - 0.02  # 3 MC standard errors of slack
        assert coverage <= 1.0 - alpha + 0.06  # and not absurdly conservative


def test_coverage_survives_heteroskedastic_but_exchangeable_noise_synthetic_only() -> None:
    """Exchangeability, not iid-ness, is the assumption — a scale mixture still qualifies."""
    rng = np.random.default_rng(7)
    n_calib, replications, alpha = 60, 3000, 0.20
    scales = rng.choice([0.5, 3.0], size=(replications, 1))
    draws = rng.standard_normal((replications, n_calib + 1)) * scales
    halfwidths = np.array([split_conformal_halfwidth(row[:n_calib], alpha) for row in draws])
    coverage = float((np.abs(draws[:, -1]) <= halfwidths).mean())
    assert coverage >= 1.0 - alpha - 0.02


def test_halfwidth_rejects_bad_input() -> None:
    with pytest.raises(ValueError, match="empty"):
        split_conformal_halfwidth(np.array([]), 0.1)
    with pytest.raises(ValueError, match="alpha must be in"):
        split_conformal_halfwidth(np.array([1.0, 2.0]), 0.0)
    with pytest.raises(ValueError, match="NaN"):
        split_conformal_halfwidth(np.array([1.0, np.nan]), 0.1)
    with pytest.raises(ValueError, match="1-D"):
        split_conformal_halfwidth(np.zeros((2, 2)), 0.1)


def test_conformal_interval_is_symmetric_around_the_forecast() -> None:
    interval = conformal_interval(np.array([1.0, -2.0]), 0.5)
    assert np.allclose(interval.lower, [0.5, -2.5])
    assert np.allclose(interval.upper, [1.5, -1.5])
    assert interval.width == 1.0
    with pytest.raises(ValueError, match="non-negative"):
        conformal_interval(np.array([1.0]), -0.1)


# ------------------------------------------------------------------ causality


def test_rolling_halfwidths_never_touch_the_present_or_the_future() -> None:
    """No-look-ahead on the transform itself.

    Entry t must be a function of residuals[t-window:t] only. Corrupting everything from
    index t onwards — including residuals[t] itself — must leave entries 0..t unchanged.
    """
    rng = np.random.default_rng(3)
    res = np.abs(rng.standard_normal(200))
    window, alpha, cut = 30, 0.2, 120

    base = rolling_conformal_halfwidths(res, window, alpha)
    tampered = res.copy()
    tampered[cut:] = 1e6
    after = rolling_conformal_halfwidths(tampered, window, alpha)

    assert np.allclose(base[: cut + 1], after[: cut + 1], equal_nan=True)
    assert not np.allclose(base[cut + 1 :], after[cut + 1 :], equal_nan=True)


def test_rolling_halfwidths_are_nan_before_the_window_is_full() -> None:
    res = np.abs(np.random.default_rng(1).standard_normal(50))
    out = rolling_conformal_halfwidths(res, 10, 0.2)
    assert np.isnan(out[:10]).all()
    assert np.isfinite(out[10:]).all()
    assert out[10] == split_conformal_halfwidth(res[:10], 0.2)


def test_rolling_halfwidths_reject_bad_window() -> None:
    with pytest.raises(ValueError, match="window must be >= 1"):
        rolling_conformal_halfwidths(np.ones(10), 0, 0.2)
    with pytest.raises(ValueError, match="1-D"):
        rolling_conformal_halfwidths(np.ones((3, 3)), 2, 0.2)


# ------------------------------------------------------------------ the Kelly half


def test_kelly_fraction_is_the_argmax_of_the_growth_proxy_closed_form() -> None:
    """Known answer: g(f) = f*mu - f^2*sigma^2/2 is maximised exactly at mu/sigma^2."""
    mu, variance = 0.08, 0.04
    optimum = kelly_fraction(mu, variance)
    assert optimum == pytest.approx(2.0)
    grid = np.linspace(-5.0, 8.0, 20001)
    values = np.array([growth_rate(f, mu, variance) for f in grid])
    assert grid[int(values.argmax())] == pytest.approx(optimum, abs=1e-3)


def test_half_kelly_keeps_three_quarters_of_the_growth_closed_form() -> None:
    """The textbook identity, derived from the quadratic: g(f*/2) / g(f*) = 3/4."""
    mu, variance = 0.06, 0.09
    full = kelly_fraction(mu, variance)
    assert growth_rate(0.5 * full, mu, variance) / growth_rate(full, mu, variance) == pytest.approx(
        0.75
    )


def test_kelly_preserves_sign_and_is_zero_without_an_edge() -> None:
    assert kelly_fraction(0.0, 0.04) == 0.0
    assert kelly_fraction(-0.08, 0.04) == pytest.approx(-2.0)


def test_kelly_and_growth_reject_non_positive_variance() -> None:
    with pytest.raises(ValueError, match="variance must be positive"):
        kelly_fraction(0.1, 0.0)
    with pytest.raises(ValueError, match="variance must be positive"):
        growth_rate(1.0, 0.1, -1.0)


# ------------------------------------------------------------------ the overlay


def test_scale_is_one_at_the_reference_width() -> None:
    assert width_scale(0.5, 0.5) == pytest.approx(1.0)
    assert width_scale(0.5, 0.5, gamma=3.0) == pytest.approx(1.0)


def test_scale_is_monotone_decreasing_in_the_interval_width() -> None:
    widths = np.linspace(0.2, 5.0, 60)
    scales = np.array([width_scale(w, 1.0, floor=0.0, cap=10.0) for w in widths])
    assert np.all(np.diff(scales) < 0.0)


@pytest.mark.parametrize("gamma", [0.5, 1.0, 2.0])
def test_scale_respects_floor_and_cap(gamma: float) -> None:
    assert width_scale(1e-9, 1.0, gamma=gamma, floor=0.1, cap=0.9) == pytest.approx(0.9)
    assert width_scale(1e9, 1.0, gamma=gamma, floor=0.1, cap=0.9) == pytest.approx(0.1)
    assert width_scale(0.0, 1.0, gamma=gamma, cap=0.7) == pytest.approx(0.7)


def test_default_cap_means_the_overlay_can_only_cut_risk() -> None:
    """cap defaults to 1.0: an overlay must not silently lever the book up."""
    base = 0.5
    sized = conformal_kelly_fraction(
        0.08, 0.04, halfwidth=0.01, reference_halfwidth=1.0, base_fraction=base
    )
    assert sized == pytest.approx(base * kelly_fraction(0.08, 0.04))


def test_composition_is_exactly_base_times_scale_times_kelly() -> None:
    mu, variance, halfwidth, reference = 0.05, 0.02, 2.0, 1.0
    expected = 0.5 * width_scale(halfwidth, reference) * kelly_fraction(mu, variance)
    assert conformal_kelly_fraction(mu, variance, halfwidth, reference) == pytest.approx(expected)
    assert expected == pytest.approx(0.5 * 0.5 * 2.5)


def test_unattainable_coverage_produces_a_zero_position() -> None:
    """An infinite conformal interval must flatten the book, not cap it."""
    sized = conformal_kelly_fraction(0.08, 0.04, float("inf"), 1.0)
    assert sized == 0.0


def test_overlay_rejects_bad_configuration() -> None:
    with pytest.raises(ValueError, match="base_fraction must be in"):
        conformal_kelly_fraction(0.05, 0.02, 1.0, 1.0, base_fraction=0.0)
    with pytest.raises(ValueError, match="reference_halfwidth must be positive"):
        width_scale(1.0, 0.0)
    with pytest.raises(ValueError, match="0 <= floor <= cap"):
        width_scale(1.0, 1.0, floor=0.8, cap=0.2)
    with pytest.raises(ValueError, match="halfwidth must be non-negative"):
        width_scale(-1.0, 1.0)
