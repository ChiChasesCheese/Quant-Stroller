"""shadow -- assembling a :class:`~quant.strategy.shadow_recorder.ShadowRecorder` for one
registered book onto a sandbox :class:`~nautilus_trader.live.node.TradingNode` (qs-x7u0).

Ties together three pieces this repo already had, none of them forked to make this land:

* :data:`~quant.papertrack.books.BOOK_REGISTRY` / :func:`~quant.papertrack.books.certify_book`
  -- the SAME certified :class:`~quant.strategy.contract.TradableToken` a live
  :class:`~quant.strategy.book_strategy.BookStrategy` run would use (qs-lve.19/qs-wnok);
* :class:`~quant.strategy.shadow_recorder.ShadowRecorder` -- decides, never trades;
* :func:`~quant.execution.trading_node.build_sandbox_node` -- qs-lve.17's credential-free
  sandbox tier, EXTENDED (``live_strategies=``) rather than forked, to accept an
  already-constructed live strategy object.

**Why this glue lives in `quant.papertrack`, not `quant.execution` or `quant.strategy`.** This
module is the one place that already legally imports all three of ``quant.strategy``,
``quant.experiment`` and ``quant.execution`` -- see :mod:`quant.papertrack.track` (imports
``quant.execution.engine``/``quant.experiment.reconcile``) and
:mod:`quant.papertrack.golden_decisions` (imports ``quant.experiment.replay_decisions`` and
``quant.papertrack.books``, which itself imports ``quant.strategy.contract``) for the
pre-existing precedent. Putting THIS glue in ``quant.strategy`` or ``quant.execution`` instead
would need a brand-new edge to the other two packages that ``uv run lint-imports``'s
acyclic-siblings contract forbids (``quant.experiment`` already imports ``quant.strategy``, so
the reverse would close a cycle -- see :mod:`quant.strategy.shadow_recorder`'s own "module-graph
note" for the same reasoning from the other side).

**Manual runbook (needs real venue credentials -- not exercised by this ticket's tests).**
``build_shadow_node`` only ASSEMBLES the node; wiring its DATA client at a real exchange socket
and calling ``node.run()`` is a separate, credentialed step -- exactly the same honest split
:mod:`quant.execution.trading_node`'s own module docstring draws for the sandbox tier it builds
on. See ``docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md`` §4B and this
module's ``__doc__`` continuation in the repo docs for the day-of checklist:

1. Add a real data client factory to the node before ``node.run()`` (mirrors
   ``scripts/ib_overnight_node.py``'s ``node.add_data_client_factory(...)`` -- this module never
   picks one, the same way :mod:`quant.execution.trading_node` deliberately leaves the
   venue-adapter fork undecided).
2. Also start an OFFLINE replay covering the same session
   (``quant replay-decisions --book <book> --start <today> --end <tomorrow> --out replay.jsonl``)
   so there is something to diff the shadow recording against afterwards.
3. Run the node for the session; ``recorder``'s ``log_path`` accumulates one JSONL line per
   decision as it happens (durable across a crash -- see
   :class:`~quant.experiment.replay_decisions.DecisionRecorder`'s docstring).
4. ``quant shadow-diff --book <book> --shadow <log_path> --replay replay.jsonl`` prints the
   divergence-rate report a human reads -- see :func:`~quant.experiment.replay_decisions.
   diff_shadow_replay`'s docstring for why this is a report, not a pass/fail gate.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from quant.backtest.nautilus_engine import _instrument_for
from quant.execution.trading_node import DEFAULT_BALANCES, DEFAULT_TRADER_ID, build_sandbox_node
from quant.experiment.replay_decisions import DecisionRecorder
from quant.papertrack.books import BOOK_REGISTRY, certify_book
from quant.strategy.shadow_recorder import ShadowRecorder


def build_shadow_node(
    book: str,
    *,
    venue: str,
    log_path: Path | None = None,
    trader_id: str = DEFAULT_TRADER_ID,
    starting_balances: tuple[str, ...] = DEFAULT_BALANCES,
) -> tuple[Any, DecisionRecorder]:
    """Build (not run) a sandbox :class:`TradingNode` carrying ``book`` as a
    :class:`~quant.strategy.shadow_recorder.ShadowRecorder`.

    Returns ``(node, recorder)``. ``node.run()`` is the caller's job (needs a real data client
    wired to a real feed -- see the module docstring's manual runbook); ``recorder`` is where
    every decision this shadow evaluates ends up, incrementally persisted to ``log_path`` (if
    given) as it happens. The exec side is Nautilus's own credential-free
    ``SandboxExecutionClient`` (qs-lve.17) -- present so the node assembles exactly like a real
    trading node would, even though :class:`ShadowRecorder` never reaches it (see that class's
    docstring for the structural argument this is not merely "unused").
    """
    if book not in BOOK_REGISTRY:
        raise ValueError(f"unknown book {book!r} -- registered: {sorted(BOOK_REGISTRY)}")
    from nautilus_trader.model.data import BarType

    spec = BOOK_REGISTRY[book]()
    token = certify_book(spec)
    instruments = {code: _instrument_for(f"{spec.market}.{code}") for code in spec.universe}
    bar_types = [BarType.from_str(f"{ins.id}-1-DAY-LAST-EXTERNAL") for ins in instruments.values()]
    nautilus_venue = next(iter(instruments.values())).id.venue

    recorder = DecisionRecorder(book=spec.name, path=log_path)
    strategy = ShadowRecorder(
        token, bar_types=bar_types, venue=nautilus_venue, on_decision=recorder.record
    )
    node = build_sandbox_node(
        trader_id=trader_id,
        venue=venue,
        starting_balances=starting_balances,
        live_strategies=[strategy],
    )
    return node, recorder
