"""Scout → beads ticket write-to-ledger channel.

When insight distillation finds "missing data / missing framework feature / worth trying but
cannot be done now", it files a beads ticket — the third exit of the "video/paper/repo ->
executable research" pipeline (the first two: running ``run_experiment`` directly, and
archiving via ``post_insight``).

Since 2026-07-18 **the only channel is bd**: ``research/backlog/*.md`` is retired and gitignored,
and there is no markdown fallback any more. Cloud/cron environments must install bd (see
``qs-g2y`` / agent-ticket-workflow).
"""

from __future__ import annotations

import json
from collections.abc import Callable

from quant.core.bd_cli import bd_executable, run_bd

#: Allowed values of the beads ``module:<name>`` label (aligned with historical module names, for easy filtering).
BACKLOG_MODULES: tuple[str, ...] = (
    "strategy-research",
    "data",
    "experiment",
    "risk",
    "portfolio",
    "deployment",
    "web",
)

_ORIGIN_TAG = "Scout auto-mining"

#: Default actor on the ticket-filing path (written to bd ``created_by``). Can be overridden by
#: ``BEADS_ACTOR`` / ``BD_ACTOR``. See ``docs/agents/issue-tracker.md`` § Agent identity.
DEFAULT_SCOUT_ACTOR = "scout-harvest"


Runner = Callable[[list[str]], str]


class BeadsUnavailableError(RuntimeError):
    """Raised when ``bd`` cannot be resolved — scout must not invent a second SoT."""


# Private aliases kept for triage / tests that import from this module.
_bd_executable = bd_executable


def _bd_runner(args: list[str], *, actor: str | None = None) -> str:
    """Run ``bd`` with optional ``--actor`` for stable ``created_by`` attribution."""
    return run_bd(args, actor=actor)


def file_ticket(
    module: str,
    *,
    title: str,
    body: str,
    source: str,
    date: str,
    runner: Runner | None = None,
) -> str:
    """Scout insight → beads ticket (the only write-to-ledger channel).

    Idempotent by title: if a ticket with the same title already exists, its id is returned and
    it is never created twice. Raises :class:`BeadsUnavailableError` when ``bd`` is not on PATH
    (no markdown is written any more).

    Defaults to ``--actor scout-harvest`` (overridable via ``BEADS_ACTOR``), so a cloud session
    never writes ``created_by`` as the vague ``Cursor Agent``.
    """
    if module not in BACKLOG_MODULES:
        raise ValueError(f"unknown backlog module {module!r}; expected one of {BACKLOG_MODULES}")
    if runner is None:
        if bd_executable() is None:
            raise BeadsUnavailableError(
                "bd is not available; install beads and retry "
                "(open work SoT is beads only — research/backlog/*.md is retired)"
            )

        def _default_runner(args: list[str]) -> str:
            return run_bd(args, actor=DEFAULT_SCOUT_ACTOR)

        runner = _default_runner
    existing = json.loads(runner(["list", "--json"]) or "[]")
    for row in existing:
        if row.get("title") == title:
            return str(row.get("id", ""))
    desc = f"{body}\n\nSource: {source} ({_ORIGIN_TAG} · {date})\nmodule: {module}"
    return runner(
        [
            "create",
            title,
            "-p",
            "2",
            "-d",
            desc,
            "-l",
            f"module:{module},type:research,origin:scout",
        ]
    )
