"""Alpha-Jungle — LLM proposes, MCTS searches, our gates dispose.

Implements the framework of Shi et al., *Navigating the Alpha Jungle: An LLM-Powered MCTS
Framework for Formulaic Alpha Factor Mining* (AAAI 2026, arXiv:2505.11122), whose authors
released no code. The paper's loop: an LLM proposes a formula string, MCTS explores the
promising branches, a backtest scores each candidate on several dimensions, the LLM refines
the weakest dimension, and Frequent Subtree Avoidance stops the search from re-deriving the
same motifs. Survivors land in an "effective alpha repository" (the paper's ``F_zoo``).

The package splits along the paper's own seams — each module deep behind a small interface:

* :mod:`~quant.alpha.jungle.dsl` — operator vocabulary + the formula-string evaluator
  (:func:`evaluate`), plus the six worked alphas from the paper's figure
  (:data:`ALPHA_JUNGLE_SEEDS`). Strictly causal by construction: an AST allowlist means
  lookahead is not expressible.
* :mod:`~quant.alpha.jungle.score` — :class:`AlphaScore`, the paper's five evaluation
  dimensions (effectiveness / diversity / turnover / stability / overfitting risk) that steer
  the search. The paper's Table 1 ablates exactly these.
* :mod:`~quant.alpha.jungle.zoo` — :class:`AlphaZoo`, the effective alpha repository.
* :mod:`~quant.alpha.jungle.fsa` — Frequent Subtree Avoidance (paper eq. 11-12).
* :mod:`~quant.alpha.jungle.proposer` — the **LLM seam**. :class:`Proposer` is a protocol, so
  the whole search runs offline and deterministically in tests
  (:class:`MutationProposer`) and against a real model in production
  (:class:`ClaudeProposer`).
* :mod:`~quant.alpha.jungle.mcts` — the search itself (UCT select / expand / evaluate /
  backprop).
* :mod:`~quant.alpha.jungle.autoloop` — cron-friendly **propose → run_queue → mutate**
  ring (one unattended round; dry-run safe; honest ``n_trials``).

Division of labour with the rest of the repo: **jungle proposes, our gates dispose.** A mined
formula is only a candidate; it earns a verdict from ``run_experiment`` (purged-CV / DSR /
PBO), never from its own search score.
"""

from __future__ import annotations

from quant.alpha.jungle.autoloop import AutoloopConfig, AutoloopReport, run_autoloop
from quant.alpha.jungle.dsl import (
    ALPHA_JUNGLE_SEEDS,
    DATA_FIELDS,
    OPERATORS,
    AlphaJungleError,
    evaluate,
    seed_factor,
    with_vwap,
)
from quant.alpha.jungle.fsa import (
    abstract_subtrees,
    forbidden_subtrees,
    frequent_subtrees,
    violates,
)
from quant.alpha.jungle.mcts import (
    MineResult,
    Node,
    mine,
    mine_from_requirements,
    select_dimension,
)
from quant.alpha.jungle.persist import formula_factor_id, save_zoo
from quant.alpha.jungle.proposer import (
    PROVIDERS,
    ClaudeProposer,
    MutationProposer,
    OpenAICompatProposer,
    Proposer,
    Provider,
    RefineRequest,
)
from quant.alpha.jungle.score import AlphaScore, rank_for_diversity, score_alpha
from quant.alpha.jungle.seeds_crossmodal import (
    CROSSMODAL_SEEDS,
    CrossModalSeed,
    seed_formulas_for_panels,
)
from quant.alpha.jungle.zoo import AlphaEntry, AlphaZoo

__all__ = [
    "ALPHA_JUNGLE_SEEDS",
    "CROSSMODAL_SEEDS",
    "DATA_FIELDS",
    "OPERATORS",
    "PROVIDERS",
    "AlphaEntry",
    "AlphaJungleError",
    "AlphaScore",
    "AlphaZoo",
    "AutoloopConfig",
    "AutoloopReport",
    "ClaudeProposer",
    "CrossModalSeed",
    "MineResult",
    "MutationProposer",
    "Node",
    "OpenAICompatProposer",
    "Proposer",
    "Provider",
    "RefineRequest",
    "abstract_subtrees",
    "evaluate",
    "forbidden_subtrees",
    "formula_factor_id",
    "frequent_subtrees",
    "mine",
    "mine_from_requirements",
    "rank_for_diversity",
    "run_autoloop",
    "save_zoo",
    "score_alpha",
    "seed_factor",
    "seed_formulas_for_panels",
    "select_dimension",
    "violates",
    "with_vwap",
]
