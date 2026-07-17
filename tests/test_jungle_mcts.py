"""Spec for the MCTS search (quant.alpha.jungle.mcts) — the paper's loop, end to end.

Every test here drives the FULL search (select -> expand -> evaluate -> backprop) with the
offline :class:`MutationProposer`, so the paper's framework runs deterministically with zero
network and zero API cost. That is the payoff of making the proposer a seam.
"""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd

from quant.alpha.jungle.mcts import Node, mine, select_dimension
from quant.alpha.jungle.proposer import MutationProposer, RefineRequest
from quant.alpha.jungle.score import AlphaScore
from quant.alpha.jungle.zoo import AlphaZoo


def _panels(n_days: int = 260, n_names: int = 12, seed: int = 0):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n_days, freq="B", tz="UTC")
    cols = [f"S{i}" for i in range(n_names)]
    close = pd.DataFrame(
        100 + np.cumsum(rng.normal(0, 1, (n_days, n_names)), axis=0), index=idx, columns=cols
    )
    return {
        "open": close.shift(1).bfill(),
        "high": close + rng.uniform(0, 1, (n_days, n_names)),
        "low": close - rng.uniform(0, 1, (n_days, n_names)),
        "close": close,
        "volume": pd.DataFrame(rng.uniform(1e6, 5e6, (n_days, n_names)), index=idx, columns=cols),
    }


def _fwd(panels):
    return panels["close"].pct_change(5, fill_method=None).shift(-5)


# ------------------------------------------------------- dimension selection (eq. 4)
def test_dimension_selection_prefers_the_weakest_dimension() -> None:
    """The paper softmaxes over NEGATIVE scores: the worst axis is the one to fix."""
    score = AlphaScore(
        effectiveness=0.9, diversity=0.01, turnover=0.9, stability=0.9, overfitting_risk=0.9
    )
    picks = [select_dimension(score, rng=np.random.default_rng(s)) for s in range(60)]
    assert picks.count("diversity") > len(picks) / 2


def test_dimension_selection_is_stochastic_not_argmin() -> None:
    """Temperature keeps the search from tunnelling on one axis forever."""
    score = AlphaScore(
        effectiveness=0.5, diversity=0.5, turnover=0.5, stability=0.5, overfitting_risk=0.5
    )
    picks = {select_dimension(score, rng=np.random.default_rng(s)) for s in range(40)}
    assert len(picks) > 1


# --------------------------------------------------------------------- the tree
def test_node_starts_unvisited_with_no_value() -> None:
    n = Node(formula="Ma(close, 5)")
    assert n.visits == 0
    assert n.total_value == 0.0
    assert n.children == []


def test_backprop_credits_every_ancestor() -> None:
    root = Node(formula="")
    child = Node(formula="Ma(close, 5)", parent=root)
    root.children.append(child)
    child.backprop(0.5)
    assert child.visits == 1 and child.total_value == 0.5
    assert root.visits == 1 and root.total_value == 0.5


def test_uct_prefers_an_unvisited_child() -> None:
    """Standard MCTS: an unexplored branch has infinite priority."""
    root = Node(formula="")
    seen = Node(formula="a", parent=root)
    seen.backprop(0.9)
    fresh = Node(formula="b", parent=root)
    root.children.extend([seen, fresh])
    root.visits = 1
    assert root.best_child() is fresh


def test_uct_prefers_the_higher_value_child_once_all_are_visited() -> None:
    root = Node(formula="")
    good = Node(formula="a", parent=root)
    bad = Node(formula="b", parent=root)
    root.children.extend([good, bad])
    for _ in range(5):
        good.backprop(0.9)
        bad.backprop(0.1)
    assert root.best_child(c=0.1) is good


# ------------------------------------------------------------------ the full loop
def test_mine_returns_a_populated_zoo_running_fully_offline() -> None:
    panels = _panels()
    zoo = mine(
        panels, _fwd(panels), proposer=MutationProposer(seed=0), iterations=12, min_ic_tstat=0.0
    ).zoo
    assert isinstance(zoo, AlphaZoo)
    assert len(zoo) > 0
    assert all(isinstance(f, str) and f for f in zoo.formulas())


def test_mined_formulas_all_evaluate() -> None:
    """A zoo entry that cannot be computed is worthless downstream."""
    from quant.alpha.jungle.dsl import evaluate

    panels = _panels()
    zoo = mine(
        panels, _fwd(panels), proposer=MutationProposer(seed=1), iterations=12, min_ic_tstat=0.0
    ).zoo
    for formula in zoo.formulas():
        assert evaluate(formula, panels).shape == panels["close"].shape


def test_mine_is_deterministic_for_a_seed() -> None:
    panels = _panels()
    a = mine(panels, _fwd(panels), proposer=MutationProposer(seed=5), iterations=10, seed=5)
    b = mine(panels, _fwd(panels), proposer=MutationProposer(seed=5), iterations=10, seed=5)
    assert a.zoo.formulas() == b.zoo.formulas()
    assert a.admission_curve == b.admission_curve


def test_mine_respects_the_zoo_capacity() -> None:
    panels = _panels()
    zoo = mine(
        panels,
        _fwd(panels),
        proposer=MutationProposer(seed=2),
        iterations=20,
        capacity=3,
        min_ic_tstat=0.0,
    ).zoo
    assert len(zoo) <= 3


def test_mine_admits_only_alphas_above_the_effectiveness_floor() -> None:
    """A zoo full of noise poisons both the FSA motifs and the few-shot examples.

    The cross-section is load-bearing: |IC| of noise scales as 1/sqrt(names), so on the
    12-name panel the other tests use, random formulas clear a |IC|>=0.05 bar within a
    handful of tries — the multiple-testing effect in miniature, and the reason a search
    score is never a verdict. At 60 names that bar is ~6 sigma of noise, so a survivor here
    would be a real bug rather than luck.
    """
    panels = _panels(n_names=60)
    zoo = mine(
        panels,
        _fwd(panels),
        proposer=MutationProposer(seed=4),
        iterations=15,
        min_effectiveness=0.99,  # |rank-IC| >= 0.0495
    )
    assert len(zoo.zoo) == 0


def test_fsa_forbids_motifs_once_the_zoo_has_them() -> None:
    """The FSA loop must actually reach the proposer — this is the paper's contribution."""
    seen: list[RefineRequest] = []

    class _Spy(MutationProposer):
        def propose(self, request: RefineRequest) -> str:
            seen.append(request)
            return super().propose(request)

    panels = _panels()
    mine(
        panels,
        _fwd(panels),
        proposer=_Spy(seed=0),
        iterations=25,
        min_effectiveness=0.0,  # admit everything so the zoo fills and motifs emerge
        min_ic_tstat=0.0,
        fsa_top_k=3,
    )
    assert any(r.forbidden for r in seen), "FSA never forbade anything"


def test_mine_with_fsa_disabled_never_forbids() -> None:
    seen: list[RefineRequest] = []

    class _Spy(MutationProposer):
        def propose(self, request: RefineRequest) -> str:
            seen.append(request)
            return super().propose(request)

    panels = _panels()
    mine(
        panels,
        _fwd(panels),
        proposer=_Spy(seed=0),
        iterations=15,
        min_effectiveness=0.0,
        min_ic_tstat=0.0,
        fsa_top_k=0,
    )
    assert not any(r.forbidden for r in seen)


def test_mine_survives_a_proposer_that_emits_garbage() -> None:
    """A real LLM will occasionally emit something unevaluable; the search must not die."""

    class _Broken:
        def propose(self, request: RefineRequest) -> str:
            return "Frobnicate(close, 5)"

    panels = _panels()
    zoo = mine(panels, _fwd(panels), proposer=_Broken(), iterations=5).zoo
    assert len(zoo) == 0  # nothing admitted, but no exception


# ------------------------------------------- the panel-scaled floor + the ablation curve
def test_mine_with_default_floor_admits_nothing_from_noise() -> None:
    """The old floor (raw |IC| >= 0.01) admitted 100/150 noise candidates on the CN panel.
    The t-stat floor asks the scale-free question, so pure noise must yield an (almost)
    empty zoo without any test-specific tuning."""
    panels = _panels(n_days=300, n_names=60)
    result = mine(panels, _fwd(panels), proposer=MutationProposer(seed=0), iterations=20)
    assert len(result.zoo) <= 1  # allow one multiple-testing fluke in 20 tries, not 2/3rds


def test_mine_returns_the_admission_curve() -> None:
    """The paper's Figure 5 (its FSA ablation) is effective-alphas-found VS generations —
    a curve, not a final count. Our first ablation compared final zoo sizes and proved
    nothing because capacity clipped both arms. The curve is the honest observable."""
    panels = _panels()
    result = mine(
        panels,
        _fwd(panels),
        proposer=MutationProposer(seed=1),
        iterations=15,
        min_ic_tstat=0.0,
        min_effectiveness=0.0,
    )
    curve = result.admission_curve
    assert len(curve) == 15  # one point per iteration, even failed ones
    assert all(b >= a for a, b in itertools.pairwise(curve))  # cumulative -> monotone
    assert curve[-1] >= len(result.zoo)  # evictions can shrink the zoo, never the curve


def test_admission_curve_counts_distinct_admissions_not_zoo_size() -> None:
    """capacity evicts from the zoo but must not rewrite history: the curve records every
    distinct formula that ever cleared the floor. This is what made the first ablation
    unreadable — final zoo size saturated at capacity for both arms."""
    panels = _panels()
    result = mine(
        panels,
        _fwd(panels),
        proposer=MutationProposer(seed=2),
        iterations=25,
        capacity=3,
        min_ic_tstat=0.0,
        min_effectiveness=0.0,
    )
    assert len(result.zoo) <= 3
    assert result.admission_curve[-1] > 3  # history kept despite eviction


def test_mine_reports_evaluated_and_failed_counts() -> None:
    class _Broken:
        def propose(self, request: RefineRequest) -> str:
            return "Frobnicate(close, 5)"

    panels = _panels()
    result = mine(panels, _fwd(panels), proposer=_Broken(), iterations=5)
    assert result.evaluated == 0
    assert result.failed_proposals == 5
    assert result.admission_curve == [0, 0, 0, 0, 0]
