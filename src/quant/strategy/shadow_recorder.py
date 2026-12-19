"""shadow_recorder -- ShadowRecorder: a :class:`~quant.strategy.book_strategy.BookStrategy`
variant that decides but never trades (qs-x7u0, the "B. Shadow run in parallel" half of
``docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md`` §4).

**Why shadow, given replay already exists.** ``quant.experiment.replay_decisions`` (qs-x8s7)
replays a book over a HISTORICAL panel -- cheap, but blind to everything that only happens on a
real feed: out-of-order arrivals, late ticks, redelivery, a reconnect mid-session. Those are
exactly the gap between "backtest Sharpe 2.0" and "live 0.8" the design spec's §1/§2 name. Shadow
closes that gap the cheap way: run the SAME certified book against the SAME real-time stream the
live path consumes, but stop one step short of a broker -- record intent, submit nothing. Any
divergence from an offline replay of the same window is then visible same-day, not at month-end
reconciliation.

**Minimal-invasive by construction, not by convention.** :class:`ShadowRecorder` changes exactly
two things versus :class:`~quant.strategy.book_strategy.BookStrategy`:

1. :meth:`_on_decision` (a hook ``BookStrategy._decide`` already calls, unconditionally, for
   EVERY evaluated decision -- including a warm-up ``None`` -- before ``_rebalance`` ever runs)
   forwards ``(moment_utc, field, weights)`` to an injected callback instead of doing nothing.
2. :meth:`_rebalance` -- the ONE method in the inherited chain that can reach
   ``_market``/``submit_order`` -- is REPLACED, not gated. A shadow instance therefore cannot
   place an order no matter what weights, account state, or position a real run would have
   produced: the code path is gone, not skipped by an ``if shadow:`` check a future edit could
   remove. That is the acceptance bar this ticket sets: "structurally impossible to place an
   order", not "remember not to". ``_market`` is ALSO overridden, purely as
   defense in depth (belt-and-suspenders) -- ``_rebalance``'s override already makes it
   unreachable through the normal decision path, but naming the invariant loudly means a future
   caller that somehow reaches it fails LOUDLY (an ``AssertionError``) instead of quietly
   submitting an order.

Everything else -- subscribing bars/quotes, arming one timer per declared moment, replaying
accumulated bars into the ``target_weights`` panel shape, computing ``asof`` -- is identical to
:class:`~quant.strategy.book_strategy.BookStrategy` and lives there exactly once. A shadow run
and a live run reach ``target_weights`` through the SAME code, which is the entire point: any
divergence a shadow-diff report finds is about the DATA (real-time vs. historical panel), never
about two strategies quietly computing decisions differently.

**Module-graph note -- why this takes a callback, not a**
:class:`~quant.experiment.replay_decisions.Decision` **by name.** ``quant.experiment`` already
imports ``quant.strategy`` (``batch_adapt.py``/``promotion.py`` read ``quant.strategy.base``), so
the reverse import here would close a cycle ``uv run lint-imports``'s acyclic-siblings contract
forbids. ``OnDecision``'s three positional values (``moment_utc``, ``field``, ``weights``) are
exactly ``Decision``'s three fields in the same order -- the caller
(:mod:`quant.papertrack.shadow`, which already legally imports both packages) is what actually
wires this callback to a :class:`~quant.experiment.replay_decisions.DecisionRecorder`, keeping
``quant.strategy`` itself free of any ``quant.experiment`` import.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import pandas as pd

from quant.strategy.book_strategy import BookStrategy
from quant.strategy.contract import TradableToken

#: ``(moment_utc, mark_field, weights)`` -- the same three values, in the same order, as
#: ``quant.experiment.replay_decisions.Decision``'s fields (see the module docstring's
#: "module-graph note" for why this is a callback shape rather than that type by name).
OnDecision = Callable[[pd.Timestamp, str, "Mapping[str, float] | None"], None]


class ShadowRecorder(BookStrategy):
    """Drives ANY certified book's decisions live, submits none of them (qs-x7u0).

    No ``# type: ignore`` needed here (unlike ``BookStrategy`` itself): mypy already sees
    ``BookStrategy`` as ``Any`` -- Nautilus's ``Strategy`` is a Cython class with no stub -- so
    subclassing it is unrestricted, not a second instance of the same suppression."""

    def __init__(
        self,
        token: TradableToken,
        *,
        bar_types: Sequence[Any],
        venue: Any,
        on_decision: OnDecision,
    ) -> None:
        super().__init__(token, bar_types=bar_types, venue=venue)
        self._on_decision_cb = on_decision

    def _on_decision(
        self, moment_utc: pd.Timestamp, field: str, weights: Mapping[str, float] | None
    ) -> None:
        """Forward every evaluated decision -- including warm-up ``None`` -- to the injected
        sink. This is the ONLY place a ShadowRecorder's decisions leave the process; there is no
        separate in-memory log to keep synchronized with it."""
        self._on_decision_cb(moment_utc, field, weights)

    def _rebalance(self, weights: Mapping[str, float]) -> None:
        """Replaces (does not call) ``BookStrategy._rebalance`` -- the sole path to
        ``_market``/``submit_order``. See the module/class docstrings for why this is the
        structural guarantee the ticket's acceptance criterion asks for."""
        return None

    def _market(self, code: str, side: Any, qty: float, *, lot: float) -> None:
        """Defense in depth only -- ``_rebalance``'s override above already makes this
        unreachable from ``_decide``. Raises rather than silently no-opping so that a future
        caller which somehow bypasses ``_rebalance`` (e.g. a refactor that calls ``_market``
        directly) fails loudly instead of quietly submitting an order from a class whose entire
        purpose is never doing that."""
        raise AssertionError(
            "ShadowRecorder._market must never be called -- shadow mode records intent only "
            "(qs-x7u0, spec §4B); reaching this means something bypassed the "
            "ShadowRecorder._rebalance override"
        )
