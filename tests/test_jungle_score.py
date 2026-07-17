"""Spec for the five evaluation dimensions (quant.alpha.jungle.score).

The paper scores every candidate on Effectiveness / Diversity / Turnover / Stability /
Overfitting-Risk and steers MCTS with them (its Table 1 ablates exactly these). Every
dimension is normalized so **higher is better and 0..1** — that shared orientation is what
lets the search pick "my weakest dimension" and ask the LLM to fix it.

Synthetic panels only — deterministic, zero network.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.jungle.score import AlphaScore, score_alpha


def _panel(values: np.ndarray, n_days: int, n_names: int) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=n_days, freq="B", tz="UTC")
    return pd.DataFrame(values, index=idx, columns=[f"S{i}" for i in range(n_names)])


def _random_pair(seed: int = 0, n_days: int = 300, n_names: int = 100):
    rng = np.random.default_rng(seed)
    fwd = _panel(rng.normal(0, 0.02, (n_days, n_names)), n_days, n_names)
    factor = _panel(rng.normal(0, 1, (n_days, n_names)), n_days, n_names)
    return factor, fwd


# ------------------------------------------------------------------ effectiveness
def test_effectiveness_is_near_zero_for_a_signal_with_no_predictive_power() -> None:
    """Scores are normalized by EFFECTIVENESS_FULL (|IC|=0.05 = full marks), so a no-skill
    signal sits near zero.

    Sample size is load-bearing, not incidental: |IC| of pure noise decays as 1/sqrt(T), so
    the noise floor here is ~0.04 (measured max 0.08 over 12 seeds) at 1500 sessions but a
    misleading ~0.11 at 300. Real panels are longer still (our CN run: 5138 sessions), so this
    is the realistic regime. That the floor exists at all is why a search score is never a
    verdict — DSR downstream is what pays for the multiple testing.
    """
    factor, fwd = _random_pair(n_days=1500)
    s = score_alpha(factor, fwd)
    assert s.effectiveness < 0.15
    # and it must be dwarfed by a genuine predictor
    assert s.effectiveness < 0.25 * score_alpha(fwd.copy(), fwd).effectiveness


def test_effectiveness_is_high_when_factor_perfectly_predicts_forward_return() -> None:
    _, fwd = _random_pair()
    s = score_alpha(fwd.copy(), fwd)  # factor == the thing it predicts
    assert s.effectiveness > 0.9


def test_effectiveness_uses_absolute_ic_so_an_inverted_signal_scores_equally() -> None:
    """Sign is learnable downstream (the paper feeds alphas to LightGBM/MLP, which fit the
    sign). Our own CN run found 4 of the 6 paper seeds have NEGATIVE rank-IC — a miner that
    rewarded signed IC would discard its best features."""
    _, fwd = _random_pair()
    positive = score_alpha(fwd.copy(), fwd)
    inverted = score_alpha(-fwd, fwd)
    assert inverted.effectiveness == pytest.approx(positive.effectiveness, abs=1e-9)


# ---------------------------------------------------------------------- diversity
def test_diversity_is_one_against_an_empty_zoo() -> None:
    """Nothing held yet -> nothing to be redundant with."""
    factor, fwd = _random_pair()
    assert score_alpha(factor, fwd, zoo_factors=[]).diversity == pytest.approx(1.0)


def test_diversity_is_zero_for_an_alpha_already_in_the_zoo() -> None:
    factor, fwd = _random_pair()
    s = score_alpha(factor, fwd, zoo_factors=[factor.copy()])
    assert s.diversity < 0.05


def test_diversity_ignores_sign_so_an_inverted_duplicate_is_still_redundant() -> None:
    """-f carries the same information as f; the zoo must not count it as a new axis."""
    factor, fwd = _random_pair()
    s = score_alpha(factor, fwd, zoo_factors=[-factor])
    assert s.diversity < 0.05


def test_diversity_is_high_for_an_alpha_uncorrelated_with_the_zoo() -> None:
    factor, fwd = _random_pair(seed=1)
    other, _ = _random_pair(seed=99)
    assert score_alpha(factor, fwd, zoo_factors=[other]).diversity > 0.8


def test_diversity_uses_the_most_correlated_zoo_member_not_the_average() -> None:
    """One redundant twin makes an alpha redundant, however many unrelated alphas we hold."""
    factor, fwd = _random_pair(seed=1)
    unrelated, _ = _random_pair(seed=99)
    s = score_alpha(factor, fwd, zoo_factors=[unrelated, factor.copy()])
    assert s.diversity < 0.05


def test_diversity_ranks_the_candidate_once_regardless_of_zoo_size() -> None:
    """Ranking is the expensive operation on a real panel (3307 names x 5138 days = 17M
    cells, ~seconds each). Re-ranking the candidate once per zoo member turns one search
    iteration into O(zoo_size) full-panel ranks — the difference between a 20-minute mine and
    a 28-hour one. The candidate must be ranked once, no matter how big the zoo is.
    """
    factor, fwd = _random_pair(seed=1)
    zoo = [_random_pair(seed=s)[0] for s in range(20, 30)]

    calls = {"n": 0}
    original = pd.DataFrame.rank

    def counting_rank(self, *a, **kw):
        calls["n"] += 1
        return original(self, *a, **kw)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(pd.DataFrame, "rank", counting_rank)
        score_alpha(factor, fwd, zoo_factors=zoo)

    # Ranks needed: candidate (1, reused for IC/turnover/diversity), fwd (1), and each zoo
    # member once (10). A per-member re-rank of the candidate would add 10 more.
    assert calls["n"] <= 1 + 1 + len(zoo), (
        f"{calls['n']} rank() calls for a {len(zoo)}-alpha zoo — the candidate is being "
        "re-ranked per zoo member"
    )


def test_diversity_accepts_precomputed_zoo_ranks() -> None:
    """The search holds the same zoo panels across every iteration, so it can rank them once
    and reuse them. Same answer, without the per-iteration re-rank."""
    from quant.alpha.jungle.score import rank_for_diversity

    factor, fwd = _random_pair(seed=1)
    other, _ = _random_pair(seed=99)
    from_panels = score_alpha(factor, fwd, zoo_factors=[other]).diversity
    from_ranks = score_alpha(factor, fwd, zoo_ranked=[rank_for_diversity(other)]).diversity
    assert from_ranks == pytest.approx(from_panels)


# ----------------------------------------------------------------------- turnover
def test_turnover_scores_one_for_a_perfectly_static_factor() -> None:
    """A factor whose cross-sectional ranking never moves costs nothing to hold."""
    _, fwd = _random_pair()
    static = pd.DataFrame(
        np.tile(np.arange(fwd.shape[1], dtype=float), (fwd.shape[0], 1)),
        index=fwd.index,
        columns=fwd.columns,
    )
    assert score_alpha(static, fwd).turnover > 0.95


def test_turnover_scores_low_for_a_factor_that_reshuffles_every_day() -> None:
    rng = np.random.default_rng(7)
    _, fwd = _random_pair()
    churn = _panel(rng.normal(0, 1, fwd.shape), fwd.shape[0], fwd.shape[1])
    assert score_alpha(churn, fwd).turnover < 0.5


# ---------------------------------------------------------------------- stability
def test_stability_is_high_when_ic_holds_the_same_sign_across_subperiods() -> None:
    _, fwd = _random_pair()
    assert score_alpha(fwd.copy(), fwd).stability > 0.9


def test_stability_is_low_when_ic_flips_sign_between_halves() -> None:
    """An alpha that works then inverts is a regime artifact, not an edge."""
    _, fwd = _random_pair(n_days=300)
    half = len(fwd) // 2
    flipped = pd.concat([fwd.iloc[:half], -fwd.iloc[half:]])
    assert score_alpha(flipped, fwd).stability < 0.5


# --------------------------------------------------------------- overfitting risk
def test_overfitting_risk_score_is_high_when_is_and_oos_ic_agree() -> None:
    _, fwd = _random_pair()
    assert score_alpha(fwd.copy(), fwd).overfitting_risk > 0.9


def test_overfitting_risk_score_is_low_when_edge_only_exists_in_sample() -> None:
    """Predictive in the first half, noise in the second = the classic overfit signature."""
    _, fwd = _random_pair(n_days=300)
    rng = np.random.default_rng(5)
    half = len(fwd) // 2
    noise = _panel(rng.normal(0, 1, (len(fwd) - half, fwd.shape[1])), len(fwd) - half, fwd.shape[1])
    noise.index = fwd.index[half:]
    overfit = pd.concat([fwd.iloc[:half], noise])
    assert score_alpha(overfit, fwd).overfitting_risk < 0.7


# --------------------------------------------------- the interface MCTS consumes
def test_all_five_dimensions_are_bounded_zero_to_one() -> None:
    factor, fwd = _random_pair()
    s = score_alpha(factor, fwd, zoo_factors=[_random_pair(seed=3)[0]])
    assert set(s.as_dict()) == {
        "effectiveness",
        "diversity",
        "turnover",
        "stability",
        "overfitting_risk",
    }
    for name, value in s.as_dict().items():
        assert 0.0 <= value <= 1.0, f"{name}={value} out of range"


def test_weakest_names_the_lowest_scoring_dimension() -> None:
    s = AlphaScore(
        effectiveness=0.9, diversity=0.1, turnover=0.8, stability=0.7, overfitting_risk=0.6
    )
    assert s.weakest() == "diversity"


def test_overall_rewards_a_better_alpha_on_every_axis() -> None:
    weak = AlphaScore(
        effectiveness=0.1, diversity=0.1, turnover=0.1, stability=0.1, overfitting_risk=0.1
    )
    strong = AlphaScore(
        effectiveness=0.9, diversity=0.9, turnover=0.9, stability=0.9, overfitting_risk=0.9
    )
    assert strong.overall() > weak.overall()


def test_overall_is_dominated_by_effectiveness() -> None:
    """Diversity/turnover are tie-breakers; a useless-but-novel alpha must not outrank a
    predictive one."""
    predictive = AlphaScore(
        effectiveness=0.9, diversity=0.0, turnover=0.0, stability=0.0, overfitting_risk=0.0
    )
    novel_but_useless = AlphaScore(
        effectiveness=0.0, diversity=1.0, turnover=1.0, stability=1.0, overfitting_risk=1.0
    )
    assert predictive.overall() > novel_but_useless.overall()


# ------------------------------------------------- IC t-stat (the panel-scaled floor)
def test_ic_tstat_is_near_zero_for_noise_on_a_small_panel() -> None:
    """The t-stat is the scale-free question: 'is this IC distinguishable from noise?'
    Raw |IC| cannot answer it — 0.01 is 40 sigma on a 3307-name panel and pure luck on a
    12-name one. The t-stat is the SAME number in both regimes."""
    factor, fwd = _random_pair(seed=3, n_days=300, n_names=12)
    assert abs(score_alpha(factor, fwd).ic_tstat) < 3.0


def test_ic_tstat_is_near_zero_for_noise_on_a_big_panel() -> None:
    factor, fwd = _random_pair(seed=3, n_days=300, n_names=300)
    assert abs(score_alpha(factor, fwd).ic_tstat) < 3.0


def test_ic_tstat_is_large_for_a_genuine_predictor() -> None:
    _, fwd = _random_pair()
    assert abs(score_alpha(fwd.copy(), fwd).ic_tstat) > 10.0


def test_ic_tstat_grows_with_sample_length_for_the_same_effect_size() -> None:
    """More evidence for the same effect size = more confidence — exactly the property the
    raw-|IC| floor lacked. Uses a NOISY real signal (signal + 5x noise) so the IC series has
    genuine variance; a perfect predictor would only exercise the degenerate sd-floor
    arithmetic, not the sqrt(T) law."""

    def noisy_t(n_days: int) -> float:
        rng = np.random.default_rng(11)
        fwd = _panel(rng.normal(0, 0.02, (n_days, 100)), n_days, 100)
        factor = fwd + _panel(rng.normal(0, 0.10, (n_days, 100)), n_days, 100)
        return score_alpha(factor, fwd).ic_tstat

    assert noisy_t(1200) > noisy_t(300) * 1.5  # ~sqrt(4)=2x expected; 1.5 leaves noise room


def test_ic_tstat_is_maximal_not_zero_for_a_zero_variance_predictor() -> None:
    """A perfectly consistent IC (zero variance, nonzero mean) is maximal evidence. The
    original implementation guarded `if sd > eps` and returned t=0 — 'no evidence' for the
    strongest possible signal. The std must be floored, never short-circuited."""
    _, fwd = _random_pair()
    assert score_alpha(fwd.copy(), fwd).ic_tstat > 1e6


def test_ic_tstat_is_sign_agnostic_like_effectiveness() -> None:
    _, fwd = _random_pair()
    assert score_alpha(-fwd, fwd).ic_tstat == pytest.approx(
        score_alpha(fwd.copy(), fwd).ic_tstat, abs=1e-9
    )


def test_ic_tstat_corrects_for_overlapping_horizon_autocorrelation() -> None:
    """h-day forward returns overlap, so daily ICs are autocorrelated and a naive t is
    inflated ~sqrt(h) (4.6x at a 21-day holding — enough to wave noise through any bar).
    The AR(1)/Kish effective-sample-size correction must price that in: the same noise
    factor scored against overlapping returns must NOT earn a higher t than against
    non-overlapping ones."""
    rng = np.random.default_rng(21)
    n_days, n_names = 800, 80
    close = _panel(100 + np.cumsum(rng.normal(0, 1, (n_days, n_names)), axis=0), n_days, n_names)
    factor = _panel(rng.normal(0, 1, (n_days, n_names)), n_days, n_names)
    fwd_1d = close.pct_change(1).shift(-1)
    fwd_21d = close.pct_change(21).shift(-21)  # heavily overlapping
    t_overlap = score_alpha(factor, fwd_21d).ic_tstat
    t_iid = score_alpha(factor, fwd_1d).ic_tstat
    # noise vs noise: both should be small, and overlap must not manufacture significance
    assert t_overlap < 4.0
    assert t_iid < 4.0
