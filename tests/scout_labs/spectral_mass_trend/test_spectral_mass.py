"""Correctness proofs for the qs-9m4h spectral-mass trend spike.

**Every number in this file is synthetic.** The AR(1) paths below have a ``phi`` we chose
ourselves; they exist to check algebra, not to say anything about markets. No Sharpe of any
traded series is computed, no verdict is issued, no ledger row is written.

What is proved: Parseval, Wiener-Khinchin, the four AR(1) closed forms against direct
summation and against a Monte-Carlo run of the actual trading rule, the zero-cost optimum
(span 1, Sharpe exactly phi), monotonicity of the optimal span in cost, and that the
position function is strictly causal.
"""

from __future__ import annotations

from itertools import pairwise

import numpy as np
import pytest
from scipy import integrate, signal

from research.scout_labs.spectral_mass_trend.spectral_mass import (
    ar1_gross_pnl,
    ar1_gross_sharpe,
    ar1_net_sharpe,
    ar1_position_variance,
    ar1_turnover,
    cost_optimal_span,
    crossover_weights,
    ewma_position,
    ewma_weights,
    expected_pnl_from_acf,
    expected_pnl_from_spectrum,
    low_frequency_mass_share,
    span_to_lambda,
    spectral_mass,
    transfer_function,
)


def _ar1_path(rng: np.random.Generator, n_obs: int, phi: float) -> np.ndarray:
    """Synthetic AR(1) with unit *marginal* variance, so sigma^2 = 1 in the closed forms."""
    eps = rng.standard_normal(n_obs) * np.sqrt(1.0 - phi**2)
    return np.asarray(signal.lfilter([1.0], [1.0, -phi], eps), dtype=float)


def _ar1_acf(phi: float, n_lags: int, variance: float = 1.0) -> np.ndarray:
    return variance * phi ** np.arange(n_lags + 1, dtype=float)


# ------------------------------------------------------------------ filters


def test_ewma_weights_sum_to_one_and_decay_geometrically() -> None:
    weights = ewma_weights(10.0, 4000)
    lam = span_to_lambda(10.0)
    assert weights.sum() == pytest.approx(1.0)
    assert weights[0] == pytest.approx(1.0 - lam)
    assert weights[5] / weights[4] == pytest.approx(lam)


def test_span_one_is_a_pure_passthrough_of_the_last_return() -> None:
    """Known answer: span 1 -> lam 0 -> h = (1, 0, 0, ...)."""
    weights = ewma_weights(1.0, 8)
    assert weights[0] == pytest.approx(1.0)
    assert np.allclose(weights[1:], 0.0)


def test_crossover_weights_sum_to_zero_so_the_filter_is_blind_to_a_constant() -> None:
    """Known answer: H(0) = sum(h) = 0 for a fast-minus-slow crossover."""
    weights = crossover_weights(5.0, 50.0, 4000)
    assert weights.sum() == pytest.approx(0.0, abs=1e-9)
    assert abs(transfer_function(weights, np.array([0.0]))[0]) == pytest.approx(0.0, abs=1e-9)


def test_filter_constructors_reject_bad_spans() -> None:
    with pytest.raises(ValueError, match="span must be >= 1"):
        ewma_weights(0.5)
    with pytest.raises(ValueError, match="n_terms must be >= 1"):
        ewma_weights(10.0, 0)
    with pytest.raises(ValueError, match="slow_span > fast_span"):
        crossover_weights(50.0, 5.0)


# ------------------------------------------------------------------ spectral identities


@pytest.mark.parametrize("span", [2.0, 10.0, 60.0])
def test_parseval_identity_holds(span: float) -> None:
    """sum h_k^2 == (1/2pi) int_{-pi}^{pi} |H(w)|^2 dw — this is what makes |H|^2 a *mass*."""
    weights = ewma_weights(span, 3000)

    def power(w: float) -> float:
        return float(abs(transfer_function(weights, np.array([w]))[0]) ** 2)

    integral, _ = integrate.quad(power, -np.pi, np.pi, limit=400)
    assert spectral_mass(weights) == pytest.approx(integral / (2.0 * np.pi), rel=1e-6)


def test_ewma_spectral_mass_matches_its_algebraic_value() -> None:
    """Known answer: sum (1-lam)^2 lam^{2k} = (1-lam)/(1+lam)."""
    for span in (3.0, 8.0, 40.0):
        lam = span_to_lambda(span)
        assert spectral_mass(ewma_weights(span, 4000)) == pytest.approx((1 - lam) / (1 + lam))


def test_transfer_function_at_zero_is_the_weight_sum() -> None:
    weights = ewma_weights(20.0, 4000)
    assert transfer_function(weights, np.array([0.0]))[0].real == pytest.approx(weights.sum())


def test_longer_spans_concentrate_more_mass_at_low_frequency() -> None:
    """The concentration statement the 'spectral mass' framing is about."""
    shares = [low_frequency_mass_share(ewma_weights(s, 2000), 0.2) for s in (2.0, 10.0, 50.0)]
    assert shares[0] < shares[1] < shares[2]
    assert shares[2] > 0.85  # a 50-span EWMA is overwhelmingly a low-pass


def test_low_frequency_share_rejects_a_cutoff_outside_the_band() -> None:
    with pytest.raises(ValueError, match=r"cutoff must be in \(0, pi\)"):
        low_frequency_mass_share(ewma_weights(5.0), 4.0)


def test_wiener_khinchin_lag_and_frequency_forms_agree_synthetic_only() -> None:
    """The identity the whole claim rests on: same PnL, two domains.

    S(w) is the AR(1) spectral density normalised so gamma(0) = 1; the lag form uses the
    matching autocovariance phi^k. Agreement here is exact mathematics, not evidence.
    """
    phi = 0.15
    weights = ewma_weights(8.0, 2000)

    def spectral_density(w: float) -> float:
        return float((1.0 - phi**2) / abs(1.0 - phi * np.exp(-1j * w)) ** 2)

    lag_form = expected_pnl_from_acf(weights, _ar1_acf(phi, weights.size))
    freq_form = expected_pnl_from_spectrum(weights, spectral_density)
    assert freq_form == pytest.approx(lag_form, rel=1e-8)


def test_expected_pnl_helpers_reject_bad_input() -> None:
    with pytest.raises(ValueError, match="need autocovariance out to lag"):
        expected_pnl_from_acf(ewma_weights(5.0, 10), np.ones(5))
    with pytest.raises(TypeError, match="spectral_density must be callable"):
        expected_pnl_from_spectrum(ewma_weights(5.0, 10), 3.0)


# ------------------------------------------------------------------ AR(1) closed forms


@pytest.mark.parametrize("span", [1.0, 5.0, 30.0])
@pytest.mark.parametrize("phi", [0.05, 0.15, -0.2])
def test_gross_pnl_closed_form_matches_direct_convolution(span: float, phi: float) -> None:
    weights = ewma_weights(span, 4000)
    direct = expected_pnl_from_acf(weights, _ar1_acf(phi, weights.size))
    assert ar1_gross_pnl(phi, span) == pytest.approx(direct, rel=1e-9)


@pytest.mark.parametrize("span", [2.0, 12.0])
@pytest.mark.parametrize("phi", [0.1, -0.3])
def test_position_variance_closed_form_matches_the_direct_double_sum(
    span: float, phi: float
) -> None:
    """V_s = sum_j sum_k h_j h_k gamma(j-k), summed explicitly rather than in closed form."""
    weights = ewma_weights(span, 600)
    lags = np.arange(weights.size)
    cov = phi ** np.abs(lags[:, None] - lags[None, :])
    direct = float(weights @ cov @ weights)
    assert ar1_position_variance(phi, span) == pytest.approx(direct, rel=1e-6)


def test_gross_sharpe_at_span_one_is_exactly_phi() -> None:
    """The sharpest closed-form consequence: no costs, shortest filter, Sharpe = phi."""
    for phi in (0.05, 0.15, 0.4):
        assert ar1_gross_sharpe(phi, 1.0) == pytest.approx(phi)


def test_gross_sharpe_decreases_with_span_so_length_is_never_free() -> None:
    phi = 0.15
    sharpes = [ar1_gross_sharpe(phi, s) for s in (1.0, 2.0, 5.0, 20.0, 100.0)]
    assert all(a > b for a, b in pairwise(sharpes))


def test_white_noise_returns_give_zero_gross_and_a_negative_net() -> None:
    """Degenerate case: no autocorrelation, no trend PnL — and costs make it strictly bad."""
    assert ar1_gross_pnl(0.0, 10.0) == pytest.approx(0.0)
    assert ar1_gross_sharpe(0.0, 10.0) == pytest.approx(0.0)
    assert ar1_net_sharpe(0.0, 10.0, cost=0.01) < 0.0


def test_closed_forms_reject_non_stationary_or_negative_cost() -> None:
    with pytest.raises(ValueError, match=r"phi must be in \(-1, 1\)"):
        ar1_gross_pnl(1.0, 10.0)
    with pytest.raises(ValueError, match="cost must be non-negative"):
        ar1_net_sharpe(0.1, 10.0, cost=-0.01)
    with pytest.raises(ValueError, match="cost must be non-negative"):
        cost_optimal_span(0.1, -1.0)
    with pytest.raises(ValueError, match="max_span must exceed 1"):
        cost_optimal_span(0.1, 0.01, max_span=1.0)


# ------------------------------------------------------------------ algebra vs simulation


def test_turnover_closed_form_matches_a_simulated_run_synthetic_only() -> None:
    rng = np.random.default_rng(11)
    phi, span = 0.15, 12.0
    path = _ar1_path(rng, 200_000, phi)
    simulated = float(np.abs(np.diff(ewma_position(path, span))).mean())
    assert ar1_turnover(phi, span) == pytest.approx(simulated, rel=0.03)


@pytest.mark.parametrize(("span", "cost"), [(5.0, 0.0), (5.0, 0.02), (20.0, 0.02), (20.0, 0.05)])
def test_analytic_net_sharpe_matches_a_monte_carlo_of_the_actual_rule(
    span: float, cost: float
) -> None:
    """The load-bearing check: the formula predicts what running the rule actually pays.

    The rule is run causally on a synthetic AR(1) path whose phi we set — position at t-1
    held into t, linear cost on every position change. Tolerance is 8%, which also bounds
    the error introduced by the formula's deliberate omission of the cost term's variance.
    """
    phi = 0.15
    rng = np.random.default_rng(4)
    path = _ar1_path(rng, 300_000, phi)
    position = ewma_position(path, span)
    pnl = position[:-1] * path[1:] - cost * np.abs(np.diff(position))
    simulated = float(pnl.mean() / pnl.std(ddof=1))
    assert ar1_net_sharpe(phi, span, cost) == pytest.approx(simulated, rel=0.08)


# ------------------------------------------------------------------ the cost-optimal span


def test_zero_cost_optimum_is_the_shortest_span() -> None:
    """Algebraic answer: lam* = 0 for every |phi| < 1 — length is bought, never earned."""
    for phi in (0.05, 0.15, 0.4):
        assert cost_optimal_span(phi, 0.0) == pytest.approx(1.0, abs=1e-3)


def test_optimal_span_increases_monotonically_with_cost() -> None:
    phi = 0.15
    spans = [cost_optimal_span(phi, c) for c in (0.0, 0.005, 0.02, 0.05, 0.1)]
    assert all(a < b for a, b in pairwise(spans))


def test_optimal_span_beats_its_neighbours_on_the_closed_form() -> None:
    phi, cost = 0.15, 0.03
    best = cost_optimal_span(phi, cost)
    peak = ar1_net_sharpe(phi, best, cost)
    grid = np.linspace(1.0, 60.0, 4000)
    assert peak >= max(ar1_net_sharpe(phi, float(s), cost) for s in grid) - 1e-9


# ------------------------------------------------------------------ causality


def test_ewma_position_is_strictly_causal_no_lookahead() -> None:
    """Corrupting the path from index t onward must not move any position before t."""
    rng = np.random.default_rng(2)
    path = _ar1_path(rng, 500, 0.2)
    cut = 300
    tampered = path.copy()
    tampered[cut:] = 1e6

    base = ewma_position(path, 15.0)
    after = ewma_position(tampered, 15.0)
    assert np.allclose(base[:cut], after[:cut])
    assert not np.allclose(base[cut:], after[cut:])


def test_ewma_position_matches_the_weight_convolution_it_claims_to_be() -> None:
    """The recursion and the impulse response must be the same filter."""
    rng = np.random.default_rng(6)
    path = rng.standard_normal(400)
    span, t = 9.0, 350
    weights = ewma_weights(span, t + 1)
    assert ewma_position(path, span)[t] == pytest.approx(float(weights @ path[t::-1]))


def test_ewma_position_rejects_bad_input() -> None:
    with pytest.raises(ValueError, match="1-D"):
        ewma_position(np.zeros((3, 3)), 5.0)
    with pytest.raises(ValueError, match="empty"):
        ewma_position(np.array([]), 5.0)
