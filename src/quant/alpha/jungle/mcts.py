"""The search — MCTS over formula space, guided by backtest feedback.

The paper's loop, assembled from the other modules in this package:

    select   — walk the tree by UCT to a promising formula (exploit good branches,
               still try unexplored ones)
    expand   — pick the node's weakest dimension (eq. 4, a softmax over negated scores)
               and ask the :class:`~quant.alpha.jungle.proposer.Proposer` to fix it,
               forbidding the zoo's frequent motifs (eq. 12)
    evaluate — compute the candidate and score it on the five dimensions
    backprop — credit the reward up the tree

What makes this the paper's contribution rather than a random-formula generator is the
feedback: every expansion is conditioned on *how the parent actually backtested* and on what
the search has already over-used. What makes it ours is the exit: :func:`mine` returns
candidates, not verdicts. A formula leaves here with a search score; it only earns a verdict
from ``run_experiment`` (purged-CV / DSR / PBO), which pays for the whole search's multiple
testing. **Jungle proposes; the gates dispose.**

Everything is injectable and seeded, so a whole search replays exactly and runs offline with
:class:`~quant.alpha.jungle.proposer.MutationProposer`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from quant.alpha.jungle.dsl import evaluate, with_vwap
from quant.alpha.jungle.fsa import forbidden_subtrees
from quant.alpha.jungle.score import (
    DEFAULT_IC_TSTAT_FLOOR,
    AlphaScore,
    rank_for_diversity,
    score_alpha,
)
from quant.alpha.jungle.zoo import AlphaZoo
from quant.alpha.providers import DataProvider, resolve_bundle

if TYPE_CHECKING:
    from quant.alpha.jungle.proposer import Proposer

from quant.alpha.jungle.proposer import RefineRequest

# Softmax temperature for picking which dimension to refine. Low enough that the weakest axis
# usually wins, high enough that the search doesn't tunnel on one axis forever.
DIMENSION_TEMPERATURE = 0.15
# UCT exploration constant. sqrt(2) is the textbook value for rewards on 0..1, which is what
# AlphaScore.overall() returns.
UCT_C = math.sqrt(2)


def select_dimension(
    score: AlphaScore,
    *,
    rng: np.random.Generator,
    temperature: float = DIMENSION_TEMPERATURE,
) -> str:
    """Paper eq. 4: sample the dimension to refine, favouring the *lowest*-scoring one.

    A softmax over negated scores — the weakest axis is the most likely pick, but not the
    certain one, so the search keeps some pressure on the other dimensions.
    """
    names = list(score.as_dict())
    values = np.array([score.as_dict()[n] for n in names], dtype=float)
    logits = -values / max(temperature, 1e-9)
    logits -= logits.max()  # stabilize
    weights = np.exp(logits)
    weights /= weights.sum()
    return str(rng.choice(names, p=weights))


@dataclass
class Node:
    """One formula in the search tree."""

    formula: str
    parent: Node | None = None
    children: list[Node] = field(default_factory=list)
    visits: int = 0
    total_value: float = 0.0
    score: AlphaScore | None = None

    @property
    def mean_value(self) -> float:
        return self.total_value / self.visits if self.visits else 0.0

    def backprop(self, reward: float) -> None:
        """Credit ``reward`` to this node and every ancestor."""
        node: Node | None = self
        while node is not None:
            node.visits += 1
            node.total_value += reward
            node = node.parent

    def uct(self, c: float = UCT_C) -> float:
        """Upper Confidence bound for Trees. Unvisited children sort first (inf)."""
        if self.visits == 0:
            return math.inf
        parent_visits = self.parent.visits if self.parent else 1
        explore = c * math.sqrt(math.log(max(parent_visits, 1)) / self.visits)
        return self.mean_value + explore

    def best_child(self, c: float = UCT_C) -> Node | None:
        """The child with the highest UCT — the branch to walk into next."""
        return max(self.children, key=lambda n: n.uct(c), default=None)


def _select(root: Node, *, max_children: int) -> Node:
    """Walk down by UCT until a node with room to grow."""
    node = root
    while len(node.children) >= max_children and node.children:
        nxt = node.best_child()
        if nxt is None:
            break
        node = nxt
    return node


@dataclass(frozen=True)
class MineResult:
    """What a search actually produced — the zoo AND the evidence about the search itself.

    ``admission_curve`` is the paper's Figure 5 observable: cumulative distinct formulas
    admitted after each iteration. Our first FSA ablation compared final zoo sizes and proved
    nothing, because ``capacity`` clipped both arms to the same number; the curve is capped by
    nothing and is what the ablation must be read from. ``evaluated``/``failed_proposals``
    make the denominator of any efficiency claim explicit.
    """

    zoo: AlphaZoo
    admission_curve: list[int]
    evaluated: int
    failed_proposals: int


def mine(
    panels: dict[str, pd.DataFrame],
    fwd: pd.DataFrame,
    *,
    proposer: Proposer,
    iterations: int = 50,
    capacity: int | None = 100,
    min_effectiveness: float = 0.2,
    min_ic_tstat: float = DEFAULT_IC_TSTAT_FLOOR,
    fsa_top_k: int = 5,
    max_children: int = 3,
    seed: int = 0,
) -> MineResult:
    """Run the search and return the effective-alpha repository it found.

    Args:
        panels: OHLCV bundle (``vwap`` supplied if absent).
        fwd: forward returns to score against — the same shape as ``panels["close"]``.
        proposer: the LLM seam. Use ``MutationProposer`` for a free, deterministic run.
        iterations: number of candidates to generate and evaluate (the paper's "search count").
        capacity: max alphas kept; the weakest is evicted past it. ``None`` for unbounded.
        min_effectiveness: effect-size floor for admission (normalized |IC|). Kept as a
            secondary knob; the load-bearing floor is ``min_ic_tstat``.
        min_ic_tstat: evidence floor for admission, in t-stat units — scale-free, so it
            means the same thing on a 12-name test panel and the 3307-name CN panel. The
            raw-|IC| floor alone admitted 100/150 noise candidates on CN (|IC|>=0.01 is
            ~40 sigma there); a zoo full of noise poisons both the FSA motifs and the
            few-shot examples.
        fsa_top_k: how many frequent motifs to forbid. ``0`` disables FSA (the paper's ablation).
        max_children: branching factor before the search must descend.
        seed: seeds dimension selection, so a run replays exactly.

    Returns:
        A :class:`MineResult` — the zoo of candidates (**not** verdicts; gate survivors
        through ``run_experiment``) plus the admission curve and proposal counts.
    """
    panels = with_vwap(panels)
    rng = np.random.default_rng(seed)
    zoo = AlphaZoo(capacity=capacity)
    root = Node(formula="")
    # Zoo members in their RANKED form, for the diversity dimension. Ranked once on admission
    # and reused for every later candidate — on a real panel (17M cells) re-ranking the zoo
    # each iteration is what turns a 20-minute mine into a 28-hour one.
    zoo_ranked: dict[str, np.ndarray] = {}
    # fwd never changes across the search — rank it once.
    fwd_ranked = fwd.rank(axis=1)

    admission_curve: list[int] = []
    admitted = 0
    evaluated = 0
    failed = 0

    for _ in range(iterations):
        node = _select(root, max_children=max_children)
        dimension = (
            select_dimension(node.score, rng=rng) if node.score is not None else "effectiveness"
        )
        forbidden = forbidden_subtrees(zoo, top_k=fsa_top_k) if fsa_top_k > 0 else frozenset()
        request = RefineRequest(
            formula=node.formula,
            score=node.score,
            dimension=dimension,
            zoo_examples=_zoo_examples_with_seed_priors(zoo, panels),
            forbidden=forbidden,
        )

        # A proposer is an untrusted generator — an LLM will occasionally emit something the
        # DSL refuses, and a search that dies on it is useless. Skip and keep going.
        try:
            formula = proposer.propose(request)
            factor = evaluate(formula, panels)
        except Exception:
            failed += 1
            admission_curve.append(admitted)
            continue
        evaluated += 1

        score = score_alpha(
            factor, fwd, zoo_ranked=list(zoo_ranked.values()), fwd_ranked=fwd_ranked
        )
        child = Node(formula=formula, parent=node, score=score)
        node.children.append(child)
        child.backprop(score.overall())

        if score.effectiveness >= min_effectiveness and score.ic_tstat >= min_ic_tstat:
            was_new = formula not in set(zoo.formulas())
            if zoo.add(formula, effectiveness=score.effectiveness) is not None:
                zoo_ranked[formula] = rank_for_diversity(factor)
                if was_new:
                    admitted += 1  # history: evictions later never rewrite this
            # A capacity eviction can drop any member, not just the newcomer — keep the
            # diversity cache in step with what the zoo actually holds.
            for gone in [f for f in zoo_ranked if f not in set(zoo.formulas())]:
                del zoo_ranked[gone]
        admission_curve.append(admitted)

    return MineResult(
        zoo=zoo,
        admission_curve=admission_curve,
        evaluated=evaluated,
        failed_proposals=failed,
    )


def _zoo_examples_with_seed_priors(
    zoo: AlphaZoo, panels: dict[str, pd.DataFrame], *, top_n: int = 8
) -> list[str]:
    """Few-shot formulas for the proposer: literature cross-modal seeds first, then zoo tops.

    :data:`~quant.alpha.jungle.seeds_crossmodal.CROSSMODAL_SEEDS` stay inert unless injected
    here — an empty zoo at iteration 0 otherwise gives the LLM no economically-literate prior.
    Only seeds whose panel fields are present in ``panels`` are included; OHLCV-only searches
    are unchanged. Seeds precede zoo discoveries so the prompt's 8-slot budget prefers priors
    until the search has filled the repository.
    """
    from quant.alpha.jungle.seeds_crossmodal import seed_formulas_for_panels

    seeds = seed_formulas_for_panels(panels)
    zoo_forms = [e.formula for e in zoo.top(top_n)]
    out: list[str] = []
    seen: set[str] = set()
    for formula in [*seeds, *zoo_forms]:
        if formula not in seen:
            seen.add(formula)
            out.append(formula)
    return out


def _proposer_field_vocab(bundle: dict[str, pd.DataFrame]) -> tuple[str, ...]:
    """Field names a proposer may emit for ``bundle`` — OHLCV base plus every non-price key.

    Keeps the historical OHLCV order first (so MutationProposer seeds stay familiar), then
    appends sorted extras (``pe``, ``short_interest``, ``fed_funds``, …). Without this,
    :func:`mine_from_requirements` can resolve a cross-modal bundle while the default
    :class:`MutationProposer` still only mutates OHLCV — a silent OHLCV-only search.
    """
    from quant.alpha.jungle.dsl import DATA_FIELDS, with_vwap

    panels = with_vwap(bundle)
    base = tuple(f for f in DATA_FIELDS if f in panels)
    extras = tuple(sorted(k for k in panels if k not in DATA_FIELDS and k != "open_"))
    return base + extras


def _apply_field_vocab(proposer: Any, vocab: tuple[str, ...]) -> Any:
    """Widen any proposer's ``_fields`` to include ``vocab``; refresh LLM system prompts.

    Applies to :class:`MutationProposer`, :class:`ClaudeProposer`, and
    :class:`OpenAICompatProposer` (anything exposing ``_fields``). Callers that need a
    restricted vocab should pass a proposer without ``_fields`` (custom Protocol impl).
    """
    fields = getattr(proposer, "_fields", None)
    if fields is None:
        return proposer
    widened = tuple(dict.fromkeys([*fields, *vocab]))
    if widened == fields:
        return proposer
    proposer._fields = widened
    if hasattr(proposer, "_system"):
        from quant.alpha.jungle.proposer import _render_system

        proposer._system = _render_system(widened)
    return proposer


def mine_from_requirements(
    requirements: tuple[str, ...],
    market: str,
    providers: list[DataProvider],
    fwd: pd.DataFrame,
    **mine_kwargs: Any,
) -> MineResult:
    """Declarative entry point: resolve ``requirements`` into a bundle via the provider seam
    (:func:`quant.alpha.providers.resolve_bundle`), then :func:`mine` over it.

    This is what lets a recipe declare ``("ohlcv", "fundamental")`` and have the search range
    over formulas that combine price with fundamentals — the field allowlist follows the
    bundle keys (see :func:`quant.alpha.jungle.dsl.evaluate`), so no OHLCV-only ceiling. The
    search machinery is unchanged; only where the bundle comes from is new.

    When ``proposer`` is omitted, a :class:`MutationProposer` is built on the resolved vocab.
    When a proposer exposes ``_fields`` (Mutation / Claude / OpenAI-compat), that vocab is
    widened so cross-modal axes are actually searchable — not merely present in the panels.

    ``resolve_bundle`` fails loud (``LookupError``) if any requirement has no provider, so a
    typo'd or unmet data axis never silently degrades into a price-only search. ``fwd`` (the
    forward returns to score against) and the ``mine`` knobs (``proposer``, ``iterations`` …)
    pass straight through.
    """
    from quant.alpha.jungle.proposer import MutationProposer

    bundle = resolve_bundle(requirements, market, providers)
    vocab = _proposer_field_vocab(bundle)
    proposer = mine_kwargs.get("proposer")
    if proposer is None:
        mine_kwargs["proposer"] = MutationProposer(fields=vocab)
    else:
        mine_kwargs["proposer"] = _apply_field_vocab(proposer, vocab)
    return mine(bundle, fwd, **mine_kwargs)
