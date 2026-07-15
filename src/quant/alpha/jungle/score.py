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


def _rank_ic(factor: Panel, fwd: Panel) -> pd.Series:
    """Per-date cross-sectional Spearman IC between the factor and the forward return."""
    f = factor.rank(axis=1)
    r = fwd.rank(axis=1)
    return f.corrwith(r, axis=1)


def _pairwise_corr(a: Panel, b: Panel) -> float:
    """|Spearman correlation| between two factor panels, pooled over all (date, name) cells."""
    x = a.rank(axis=1).to_numpy().ravel()
    y = b.reindex(index=a.index, columns=a.columns).rank(axis=1).to_numpy().ravel()
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 3:
        return 0.0
    sx, sy = x[ok].std(), y[ok].std()
    if sx == 0 or sy == 0:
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


@dataclass(frozen=True)
class AlphaScore:
    """One candidate's five dimensions, each higher-is-better on 0..1."""

    effectiveness: float
    diversity: float
    turnover: float
    stability: float
    overfitting_risk: float

    def as_dict(self) -> dict[str, float]:
        return asdict(self)

    def weakest(self) -> str:
        """The dimension to ask the LLM to fix next (the paper's refinement target)."""
        return min(self.as_dict().items(), key=lambda kv: kv[1])[0]

    def overall(self) -> float:
        """The scalar MCTS reward: a weighted blend, dominated by effectiveness."""
        return float(sum(_WEIGHTS[k] * v for k, v in self.as_dict().items()))


def _turnover_score(factor: Panel) -> float:
    """1 - mean |Δ cross-sectional percentile| per day, so static=1 and reshuffling=~0."""
    pct = factor.rank(axis=1, pct=True)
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
) -> AlphaScore:
    """Score ``factor`` against forward returns ``fwd`` on the paper's five dimensions.

    ``zoo_factors`` are the factor panels already accepted into the repository; diversity is
    measured against the *most* correlated of them.
    """
    ic = _rank_ic(factor, fwd).dropna()
    # ABSOLUTE IC: the sign is learnable downstream (the paper's own IC table is for a
    # LightGBM/MLP trained ON the alphas, not for trading each raw formula directionally).
    raw_ic = float(np.abs(ic.mean())) if len(ic) else 0.0
    effectiveness = float(np.clip(raw_ic / EFFECTIVENESS_FULL, 0.0, 1.0))

    # Diversity against the CLOSEST zoo member (not the mean): a single redundant twin makes
    # the candidate redundant no matter how many unrelated alphas we already hold. |corr|
    # because -f carries the same information as f.
    worst = max((_pairwise_corr(factor, z) for z in zoo_factors), default=0.0)
    diversity = float(np.clip(1.0 - worst, 0.0, 1.0))

    return AlphaScore(
        effectiveness=effectiveness,
        diversity=diversity,
        turnover=_turnover_score(factor),
        stability=_stability_score(ic),
        overfitting_risk=_overfitting_score(ic),
    )
