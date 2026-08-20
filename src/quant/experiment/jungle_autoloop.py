"""Jungle autoloop — unattended propose → run_queue → ledger → mutate.

Closes the G2.2 gap: jungle / cross-modal already mine and score, but the propose→gate→
mutate ring still needed a human CLI. This module is the cron-friendly single entry that
runs **one unattended round**:

1. :class:`~quant.alpha.jungle.proposer.Proposer` emits a batch of jungle-DSL formulas
2. each becomes an :class:`~quant.alpha.spec.AlphaDef` (``source="jungle"``)
3. :func:`~quant.experiment.alpha_queue.run_queue` gates them via ``run_experiment`` → ledger
4. REJECT rows are mutated and re-submitted through the same queue

Honesty invariants (pinned by tests):

* ``n_trials`` = campaign size (propose + mutate waves), never cherry-picked survivors
* ``dry_run=True`` plans both waves and **never** calls the queue / writes ledger
* search score is never a verdict — only ``run_queue`` / ``run_experiment`` dispose

Related but out of scope: zoo battery Prefect (``qs-1xb``), RD-Agent eval (``qs-g6c``).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from quant.alpha.jungle.proposer import MutationProposer, Proposer, RefineRequest
from quant.alpha.providers import DataProvider, OHLCVProvider
from quant.alpha.spec import AlphaDef
from quant.experiment.alpha_queue import run_queue
from quant.experiment.harness import ExperimentResult

RunQueueFn = Callable[..., list[ExperimentResult]]

#: Default ledger root for the cron/CLI entry (``quant jungle-autoloop``); a bare research
#: helper root, not the fornax lake.
DEFAULT_LEDGER = Path("research/ledger/jungle_autoloop")


def default_providers(market: str, *, start: str = "2010-01-01") -> list[Any]:
    """OHLCV-only providers for the autoloop smoke path (cross-modal is out of scope).

    Lives here (not in the CLI) so ``quant jungle-autoloop`` stays a thin wrapper over
    :func:`run_autoloop` — provider assembly is autoloop-library concern, not click glue.

    ``list[Any]`` (not ``list[DataProvider]``), matching ``research/alpha_queue_run.py``'s
    own provider-list typing: ``OHLCVProvider.provides = ("ohlcv",)`` is a fixed 1-tuple
    literal, which mypy infers as ``tuple[str]`` — invariant against the protocol's
    ``tuple[str, ...]`` inside a ``list[...]``. A real type mismatch would still be caught
    at :func:`run_autoloop`'s own ``providers: list[DataProvider]`` parameter.
    """
    _ = market  # reserved for future CN universe / cross-modal wiring
    return [OHLCVProvider(start=start)]


@dataclass(frozen=True)
class AutoloopConfig:
    """Knobs for one unattended round (defaults sized for hermetic / cron smoke)."""

    market: str = "us.stock"
    batch_size: int = 3
    family: str = "jungle_autoloop"
    horizon: int = 21
    seed: int = 0
    name_prefix: str = "jal"


@dataclass(frozen=True)
class AutoloopReport:
    """Outcome of :func:`run_autoloop` — evidence for cron logs / READY receipts."""

    dry_run: bool
    n_trials: int
    proposed: tuple[AlphaDef, ...]
    gated: tuple[ExperimentResult, ...] = ()
    mutated: tuple[AlphaDef, ...] = ()
    re_gated: tuple[ExperimentResult, ...] = ()
    detail: dict[str, Any] = field(default_factory=dict)

    def summary_line(self) -> str:
        mode = "dry-run" if self.dry_run else "live"
        return (
            f"jungle-autoloop[{mode}]: proposed={len(self.proposed)} "
            f"gated={len(self.gated)} mutated={len(self.mutated)} "
            f"re_gated={len(self.re_gated)} n_trials={self.n_trials}"
        )


def _to_alpha(
    formula: str,
    *,
    idx: int,
    config: AutoloopConfig,
    n_trials: int,
    wave: str,
) -> AlphaDef:
    return AlphaDef(
        name=f"{config.name_prefix}_{wave}_{idx}",
        formula=formula,
        market=config.market,
        horizon=config.horizon,
        long_short=config.market != "cn.stock",
        n_trials=n_trials,
        family=config.family,
        source="jungle",
        mechanism="jungle-autoloop",
        extra={"dialect": "jungle", "wave": wave},
    )


def _propose_batch(
    proposer: Proposer,
    *,
    n: int,
    parents: Sequence[str] | None = None,
    dimension: str = "effectiveness",
) -> list[str]:
    """Emit ``n`` formulas. ``parents`` (if given) seeds one mutation per parent."""
    out: list[str] = []
    if parents:
        for parent in parents:
            out.append(
                proposer.propose(
                    RefineRequest(
                        formula=parent,
                        score=None,
                        dimension=dimension,
                        zoo_examples=(),
                        forbidden=frozenset(),
                    )
                )
            )
        return out
    for _ in range(n):
        out.append(
            proposer.propose(
                RefineRequest(
                    formula="",
                    score=None,
                    dimension=dimension,
                    zoo_examples=(),
                    forbidden=frozenset(),
                )
            )
        )
    return out


def _stamp_n_trials(alphas: list[AlphaDef], n_trials: int) -> list[AlphaDef]:
    return [replace(a, n_trials=n_trials) for a in alphas]


def run_autoloop(
    *,
    providers: list[DataProvider],
    ledger_root: Path,
    proposer: Proposer | None = None,
    config: AutoloopConfig | None = None,
    dry_run: bool = False,
    run_queue_fn: RunQueueFn | None = None,
    **queue_kwargs: Any,
) -> AutoloopReport:
    """Run one unattended jungle round (or plan it under ``dry_run``).

    ``run_queue_fn`` defaults to :func:`~quant.experiment.alpha_queue.run_queue` and is
    injectable so tests can assert the gate path is taken (and skipped under dry-run)
    without inventing a second API.
    """
    cfg = config or AutoloopConfig()
    prop: Proposer = proposer or MutationProposer(seed=cfg.seed)
    queue = run_queue_fn or run_queue

    formulas = _propose_batch(prop, n=cfg.batch_size)
    proposed = [
        _to_alpha(f, idx=i, config=cfg, n_trials=cfg.batch_size, wave="p")
        for i, f in enumerate(formulas)
    ]

    if dry_run:
        # Plan the mutate wave as-if every proposal rejected — shape of the loop without
        # calling gates or writing ledger. n_trials is the full planned campaign size.
        mut_formulas = _propose_batch(prop, n=len(formulas), parents=formulas)
        n_trials = len(proposed) + len(mut_formulas)
        mutated = [
            _to_alpha(f, idx=i, config=cfg, n_trials=n_trials, wave="m")
            for i, f in enumerate(mut_formulas)
        ]
        return AutoloopReport(
            dry_run=True,
            n_trials=n_trials,
            proposed=tuple(_stamp_n_trials(proposed, n_trials)),
            mutated=tuple(mutated),
            detail={"phases": ("propose", "mutate-plan")},
        )

    # Wave 1 — gate the proposals. Stamp batch-size bill; mutate wave upgrades the bill.
    wave1 = _stamp_n_trials(proposed, cfg.batch_size)
    gated = queue(wave1, providers=providers, ledger_root=ledger_root, **queue_kwargs)

    # Map results back to formulas via content_id (queue may drop None / skips).
    by_id = {a.content_id(): a for a in wave1}
    rejects: list[AlphaDef] = []
    for res in gated:
        alpha = by_id.get(res.exp_id)
        if alpha is not None and res.verdict == "REJECT":
            rejects.append(alpha)

    if not rejects:
        return AutoloopReport(
            dry_run=False,
            n_trials=len(proposed),
            proposed=tuple(proposed),
            gated=tuple(gated),
            detail={"phases": ("propose", "gate"), "n_reject": 0},
        )

    mut_formulas = _propose_batch(
        prop,
        n=len(rejects),
        parents=[a.formula for a in rejects],
        dimension="effectiveness",
    )
    n_trials = len(proposed) + len(mut_formulas)
    mutated = [
        _to_alpha(f, idx=i, config=cfg, n_trials=n_trials, wave="m")
        for i, f in enumerate(mut_formulas)
    ]
    re_gated = queue(
        _stamp_n_trials(mutated, n_trials),
        providers=providers,
        ledger_root=ledger_root,
        **queue_kwargs,
    )
    return AutoloopReport(
        dry_run=False,
        n_trials=n_trials,
        proposed=tuple(proposed),
        gated=tuple(gated),
        mutated=tuple(mutated),
        re_gated=tuple(re_gated),
        detail={"phases": ("propose", "gate", "mutate", "re-gate"), "n_reject": len(rejects)},
    )
