"""The five evaluation dimensions that steer the search.

The paper scores each candidate alpha on Effectiveness / Diversity / Turnover / Stability /
Overfitting-Risk and feeds those numbers back to the LLM as "here is your weakest axis, fix
it" (its Table 1 ablates exactly these, and MCTS+FSA with all five is its best row).

Every dimension is normalized **higher-is-better on 0..1**. That shared orientation is the
module's whole point: it lets :mod:`~quant.alpha.jungle.mcts` combine them into one reward and
pick a refinement axis by "lowest score" without special-casing which way each metric runs.

This is a *search* score, not a verdict. Nothing here deflates for multiple testing — that is
``run_experiment``'s job (purged-CV / DSR / PBO). Jungle proposes, the gates dispose.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import TypeAlias

import numpy as np
import pandas as pd

Panel: TypeAlias = pd.DataFrame


def rank_for_diversity(panel: Panel) -> np.ndarray:
    """Cross-sectionally rank ``panel`` and flatten it — the input diversity actually needs.

    Ranking is the expensive step on a real panel (3307 names x 5138 days = 17M cells), and
    the search compares every candidate against the *same* zoo members on every iteration.
    Exposing the ranked form lets the caller rank each zoo member once and reuse it, instead
    of paying O(zoo_size) full-panel ranks per iteration.
    """
    return np.asarray(panel.rank(axis=1).to_numpy().ravel(), dtype=float)


def _corr_ranked(x: np.ndarray, y: np.ndarray) -> float:
    """|correlation| between two already-ranked, flattened panels (i.e. Spearman)."""
    if x.shape != y.shape:
        return 0.0
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 3:
        return 0.0
    if x[ok].std() == 0 or y[ok].std() == 0:
        return 0.0
    return float(abs(np.corrcoef(x[ok], y[ok])[0, 1]))


# Effectiveness dominates: diversity/turnover/stability are tie-breakers among alphas that
# actually predict something. A novel-but-useless alpha must never outrank a predictive one,
# so effectiveness carries more weight than the other four combined. Its scale is set by
# EFFECTIVENESS_FULL below.
_WEIGHTS = {
    "effectiveness": 0.60,
    "diversity": 0.10,
    "turnover": 0.10,
    "stability": 0.10,
    "overfitting_risk": 0.10,
}
# |rank-IC| that counts as a "full marks" alpha. The paper reports ~0.05 on CSI1000 and our
# own CN run of its seeds landed at 0.01-0.046, so 0.05 is the realistic ceiling for daily
# cross-sectional equity — normalizing by it keeps effectiveness spread across 0..1 instead of
# squashed near zero (which would make the reward all tie-breaker).
EFFECTIVENESS_FULL = 0.05

# Admission floor for the zoo, in units of the IC's own t-statistic.
#
# Raw |IC| cannot express "distinguishable from noise", because the noise floor moves with
# the panel: |IC| >= 0.01 is pure luck on 12 names and ~40 sigma on the 3307-name CN panel.
# Our first CN mine used a raw floor and admitted 100 of 150 candidates — a zoo of noise,
# which then poisons both the FSA motifs and the few-shot examples. The t-stat asks the
# scale-free question instead and is the SAME number in both regimes.
#
# 3.0 is deliberately stricter than the usual 2.0: a miner evaluates hundreds of candidates,
# so its per-candidate bar has to sit above what multiple testing will throw up by chance.
# It is still only an admission filter, never a verdict — DSR downstream is what actually
# pays for the search.
DEFAULT_IC_TSTAT_FLOOR = 3.0


@dataclass(frozen=True)
class AlphaScore:
    """One candidate's five dimensions, each higher-is-better on 0..1.

    ``ic_tstat`` rides along but is **not** a dimension — it is the diagnostic the admission
    floor uses (see :data:`DEFAULT_IC_TSTAT_FLOOR`), deliberately kept out of
    :meth:`as_dict` so it never leaks into the reward or the refinement-target softmax.
    """

    effectiveness: float
    diversity: float
    turnover: float
    stability: float
    overfitting_risk: float
    ic_tstat: float = 0.0

    def as_dict(self) -> dict[str, float]:
        """The five scoring dimensions only — the search reward and the weakest-axis pick."""
        d = asdict(self)
        d.pop("ic_tstat", None)
        return d

    def weakest(self) -> str:
        """The dimension to ask the LLM to fix next (the paper's refinement target)."""
        return min(self.as_dict().items(), key=lambda kv: kv[1])[0]

    def overall(self) -> float:
        """The scalar MCTS reward: a weighted blend, dominated by effectiveness."""
        return float(sum(_WEIGHTS[k] * v for k, v in self.as_dict().items()))


def _turnover_score(factor_ranked: Panel) -> float:
    """1 - mean |Δ cross-sectional percentile| per day, so static=1 and reshuffling=~0.

    Takes the already-ranked panel (ranks -> percentiles by dividing by the day's name count)
    so the caller pays for one rank, not two.
    """
    n = factor_ranked.notna().sum(axis=1).replace(0, np.nan)
    pct = factor_ranked.div(n, axis=0)
    churn = pct.diff().abs().mean(axis=1).mean()
    if not np.isfinite(churn):
        return 0.0
    # A uniform random reshuffle moves each name ~1/3 of the unit interval per day; scale so
    # that lands near 0 rather than at a misleadingly-decent 0.67.
    return float(np.clip(1.0 - 3.0 * churn, 0.0, 1.0))


def _stability_score(ic: pd.Series, n_blocks: int = 4) -> float:
    """Fraction of sub-periods whose IC keeps the full-sample sign.

    An alpha that predicts in one regime and inverts in the next is a regime artifact, not an
    edge; splitting the IC series into blocks catches that where a full-sample mean hides it.
    """
    if len(ic) < n_blocks:
        return 0.0
    overall_sign = np.sign(ic.mean())
    if overall_sign == 0:
        return 0.0
    blocks = np.array_split(ic.to_numpy(), n_blocks)
    agree = [np.sign(np.mean(b)) == overall_sign for b in blocks if len(b)]
    return float(np.mean(agree)) if agree else 0.0


def _overfitting_score(ic: pd.Series) -> float:
    """1 - |IS-OOS IC gap| / |IS IC|, on a chronological half-split.

    The classic overfit signature is an edge that exists in the first half and evaporates in
    the second; this scores that shape down without needing a second dataset.
    """
    if len(ic) < 4:
        return 0.0
    half = len(ic) // 2
    is_ic, oos_ic = ic.iloc[:half].mean(), ic.iloc[half:].mean()
    denom = abs(is_ic)
    if denom < 1e-12:
        return 0.0
    return float(np.clip(1.0 - abs(is_ic - oos_ic) / denom, 0.0, 1.0))


def score_alpha(
    factor: Panel,
    fwd: Panel,
    *,
    zoo_factors: Sequence[Panel] = (),
    zoo_ranked: Sequence[np.ndarray] = (),
    fwd_ranked: Panel | None = None,
) -> AlphaScore:
    """Score ``factor`` against forward returns ``fwd`` on the paper's five dimensions.

    Diversity is measured against the *most* correlated alpha already in the repository.
    Supply those either as panels (``zoo_factors``, convenient) or pre-ranked via
    :func:`rank_for_diversity` (``zoo_ranked``, what the search uses — it holds the same zoo
    across iterations, so ranking each member once instead of once per candidate is the
    difference between a 20-minute mine and a 28-hour one).

    ``fwd_ranked`` is the same trick for the forward returns: they are identical across every
    candidate in a search, so the caller can rank them once.
    """
    # Rank the candidate ONCE and reuse it for IC, turnover, and diversity. Ranking is the
    # expensive op; doing it per zoo member is what makes a real-panel search intractable.
    factor_ranked = factor.rank(axis=1)

    fwd_r = fwd.rank(axis=1) if fwd_ranked is None else fwd_ranked
    ic = factor_ranked.corrwith(fwd_r, axis=1).dropna()
    # ABSOLUTE IC: the sign is learnable downstream (the paper's own IC table is for a
    # LightGBM/MLP trained ON the alphas, not for trading each raw formula directionally).
    raw_ic = float(np.abs(ic.mean())) if len(ic) else 0.0
    effectiveness = float(np.clip(raw_ic / EFFECTIVENESS_FULL, 0.0, 1.0))

    # |t| of the per-date IC series: mean / (std / sqrt(T_eff)). This is what "effective"
    # should have meant all along — |IC| alone conflates effect size with sample evidence,
    # and its noise floor moves with the panel while this does not.
    #
    # Two traps, both caught by tests:
    # * The std is FLOORED, not guarded: a zero-variance IC with a nonzero mean is a
    #   perfectly consistent predictor — maximal evidence, not "no evidence". An early
    #   `if sd > eps` guard returned t=0 for exactly the strongest possible signal.
    # * T is the EFFECTIVE sample size, not the raw count. Forward returns over an h-day
    #   horizon overlap, so consecutive daily ICs are autocorrelated and the naive t is
    #   inflated by ~sqrt(h) (4.6x at our 21-day holding — enough to wave noise through
    #   any threshold). The AR(1)/Kish correction T_eff = T*(1-rho)/(1+rho) is estimated
    #   from the IC series itself, so no horizon parameter needs threading through.
    ic_tstat = 0.0
    if len(ic) > 2:
        sd = max(float(ic.std(ddof=1)), 1e-12)
        rho = float(ic.autocorr(lag=1)) if sd > 1e-12 else 0.0
        if not np.isfinite(rho):
            rho = 0.0
        rho = float(np.clip(rho, 0.0, 0.99))  # negative rho would *raise* t; stay conservative
        t_eff = len(ic) * (1.0 - rho) / (1.0 + rho)
        ic_tstat = float(abs(ic.mean()) / (sd / np.sqrt(max(t_eff, 1.0))))

    # Diversity against the CLOSEST zoo member (not the mean): a single redundant twin makes
    # the candidate redundant no matter how many unrelated alphas we already hold. |corr|
    # because -f carries the same information as f.
    x = np.asarray(factor_ranked.to_numpy().ravel(), dtype=float)
    others = list(zoo_ranked) + [rank_for_diversity(z) for z in zoo_factors]
    worst = max((_corr_ranked(x, y) for y in others), default=0.0)
    diversity = float(np.clip(1.0 - worst, 0.0, 1.0))

    return AlphaScore(
        effectiveness=effectiveness,
        diversity=diversity,
        turnover=_turnover_score(factor_ranked),
        stability=_stability_score(ic),
        overfitting_risk=_overfitting_score(ic),
        ic_tstat=ic_tstat,
    )
