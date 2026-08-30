"""Re-runnable reconciliation between scout verdicts and the ticket record.

Isolated diagnostic for scout tickets **qs-zn6a** (scout verdicts and ``bd`` have no
reconciliation: accept verdicts point at tickets that do not exist, and ticket creation can
fail silently) and **qs-63hw** (hold verdicts are invisible to ``bd ready``).

This is a **report**, not a fix and not a mutation. It creates no ticket, closes no ticket,
edits no verdict file, and writes nothing anywhere. The repair belongs to qs-zn6a's own fix
(``verdict.ticket_id`` must store a structured id, not a slab of ``bd`` stdout) and to a
red probe under ``tests/probes/`` — both of which live in ``src/quant`` / ``tests/probes``
territory that this spike deliberately does not touch.

Two lookup paths, like ``mkdocs_hooks/live_research.py``
--------------------------------------------------------
A cloud build has no ``bd`` workspace, so the ticket universe is read from whichever source
is available:

1. ``bd list --all --json`` when the binary answers (authoritative, includes closed);
2. otherwise ``research/backlog/tickets.jsonl`` — the committed mirror.

Running it with the mirror only is still useful: the mirror is what the docs site renders,
so drift between the two is itself a finding, and this script reports that drift when both
sources are readable.

How a verdict is classified
---------------------------
``accept`` verdicts must resolve to a real ticket. Five outcomes:

* ``LINKED``      — the recorded id exists in the ticket universe.
* ``GHOST``       — an id was recorded but no such ticket exists (built in a lost workspace).
* ``UNRECORDED``  — no id at all, or a placeholder (``PENDING-BD``), i.e. creation failed silently.
* ``RETIRED_MD``  — the id is a path into ``research/backlog/*.md``, a channel retired in 2026-07.
* ``RECOVERED``   — no valid recorded id, **but** some ticket's text cites this verdict file
  or idea id, so a later recovery pass has covered it. Reported separately from ``LINKED``
  because the *record* is still broken even though the work is visible.

``hold`` verdicts are listed rather than graded: each one is waiting for a human sentence.
They are split into ``WOULD_BE_ACCEPT`` (the rationale says so in as many words — these were
blocked on infrastructure, not judgement) and ``NEEDS_HUMAN`` (a real open question).

``reject`` verdicts are counted only; a reject needs no ticket.

Usage
-----
``uv run python -m research.scout_labs.verdict_recon.verdict_ticket_recon [--json] [--repo PATH]``
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "ReconReport",
    "VerdictRow",
    "classify_verdict",
    "extract_ticket_ids",
    "format_report",
    "load_tickets",
    "load_verdicts",
    "reconcile",
]

#: bd ids look like ``qs-a1b2`` and sub-tickets like ``qs-e1nu.19``.
_TICKET_RE = re.compile(r"\bqs-[0-9a-z]+(?:\.[0-9]+)?\b")
#: the shape bd's stdout takes — preferred over a bare scan of the whole slab
_CREATED_RE = re.compile(r"Created issue:\s*(qs-[0-9a-z]+(?:\.[0-9]+)?)")
#: placeholders that mean "creation did not happen"
_PLACEHOLDERS = frozenset({"", "PENDING-BD", "PENDING", "NONE", "N/A"})
#: phrases a reviewer used when the verdict was really an accept blocked on infrastructure
_WOULD_BE_ACCEPT = (
    "would-be accept",
    "本属 accept",
    "本属accept",
    "判决应为 accept",
    "intended verdict = accept",
    "转为真实 accept",
)

LINKED = "LINKED"
GHOST = "GHOST"
UNRECORDED = "UNRECORDED"
RETIRED_MD = "RETIRED_MD"
RECOVERED = "RECOVERED"
WOULD_BE_ACCEPT = "WOULD_BE_ACCEPT"
NEEDS_HUMAN = "NEEDS_HUMAN"
REJECTED = "REJECTED"


@dataclass(frozen=True)
class VerdictRow:
    """One verdict and what the ticket record says about it."""

    idea_id: str
    decision: str
    status: str
    recorded: str
    resolved_ids: tuple[str, ...]
    covering_tickets: tuple[str, ...]
    title: str
    priority: int | None
    module: str | None
    reviewed_at: str

    @property
    def is_broken_record(self) -> bool:
        """True when an ``accept`` cannot be traced to a live ticket by its own record."""
        return self.status in {GHOST, UNRECORDED, RETIRED_MD, RECOVERED}


@dataclass
class ReconReport:
    """Everything the diagnostic found, in one serialisable object."""

    ticket_source: str
    n_verdicts: int
    n_tickets: int
    rows: list[VerdictRow] = field(default_factory=list)
    mirror_only: list[str] = field(default_factory=list)
    bd_only: list[str] = field(default_factory=list)

    def by_status(self, *statuses: str) -> list[VerdictRow]:
        wanted = set(statuses)
        return [r for r in self.rows if r.status in wanted]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for row in self.rows:
            out[row.status] = out.get(row.status, 0) + 1
        return dict(sorted(out.items()))


# ------------------------------------------------------------------ loading


def load_verdicts(repo: Path) -> list[dict[str, Any]]:
    """Read every committed verdict file. Order is stable (sorted by filename)."""
    root = repo / "research" / "ideas" / "verdicts"
    if not root.is_dir():
        raise FileNotFoundError(f"no verdict directory at {root}")
    out: list[dict[str, Any]] = []
    for path in sorted(root.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload.setdefault("idea_id", path.stem)
        payload["_path"] = str(path.relative_to(repo))
        out.append(payload)
    return out


def _load_bd(timeout: float) -> list[dict[str, Any]] | None:
    try:
        proc = subprocess.run(
            ["bd", "list", "--all", "--json"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        parsed = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, list) else None


def _load_mirror(repo: Path) -> list[dict[str, Any]] | None:
    path = repo / "research" / "backlog" / "tickets.jsonl"
    if not path.is_file():
        return None
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def load_tickets(
    repo: Path, *, prefer_bd: bool = True, timeout: float = 120.0
) -> tuple[list[dict[str, Any]], str, list[dict[str, Any]] | None]:
    """Return ``(tickets, source_label, mirror_or_none)``.

    ``bd`` is authoritative when it answers; the mirror is the cloud-build fallback. When
    both are readable the mirror is returned as well so the caller can report drift.
    """
    mirror = _load_mirror(repo)
    bd = _load_bd(timeout) if prefer_bd else None
    if bd is not None:
        return bd, "bd list --all --json", mirror
    if mirror is not None:
        return mirror, "research/backlog/tickets.jsonl (bd unavailable)", None
    raise FileNotFoundError("neither bd nor research/backlog/tickets.jsonl is readable")


# ------------------------------------------------------------------ classification


def extract_ticket_ids(recorded: str) -> tuple[str, ...]:
    """Pull ticket ids out of whatever ``verdict.ticket_id`` happens to hold.

    The field is *supposed* to hold an id. In practice it holds an entire slab of ``bd``
    stdout (banner lines included), a retired markdown path, a placeholder, or nothing —
    which is the first of the two defects qs-zn6a names. The ``Created issue:`` form is
    preferred; a bare scan is the fallback.
    """
    if not recorded:
        return ()
    created = _CREATED_RE.findall(recorded)
    if created:
        return tuple(dict.fromkeys(created))
    return tuple(dict.fromkeys(_TICKET_RE.findall(recorded)))


def _covering_tickets(
    idea_id: str, verdict_path: str, tickets: Sequence[dict[str, Any]]
) -> tuple[str, ...]:
    """Tickets whose own text cites this verdict — i.e. a recovery pass already covered it."""
    needles = [n for n in (idea_id, Path(verdict_path).name if verdict_path else "") if n]
    found: list[str] = []
    for ticket in tickets:
        blob = " ".join(
            str(ticket.get(key, "")) for key in ("description", "notes", "acceptance_criteria")
        )
        if any(needle in blob for needle in needles):
            found.append(str(ticket.get("id", "")))
    return tuple(dict.fromkeys(f for f in found if f))


def classify_verdict(
    verdict: dict[str, Any], known_ids: frozenset[str], tickets: Sequence[dict[str, Any]]
) -> VerdictRow:
    """Grade one verdict against the ticket universe. Pure — reads nothing from disk."""
    decision = str(verdict.get("decision", "")).lower()
    recorded = str(verdict.get("ticket_id") or "")
    idea_id = str(verdict.get("idea_id", ""))
    rationale = str(verdict.get("rationale", "")).lower()
    ids = extract_ticket_ids(recorded)
    covering = _covering_tickets(idea_id, str(verdict.get("_path", "")), tickets)

    if decision == "reject":
        status = REJECTED
    elif decision == "hold":
        status = (
            WOULD_BE_ACCEPT
            if any(marker in rationale for marker in _WOULD_BE_ACCEPT)
            else NEEDS_HUMAN
        )
    elif decision == "accept":
        if ids and any(tid in known_ids for tid in ids):
            status = LINKED
        elif covering:
            status = RECOVERED
        elif ids:
            status = GHOST
        elif ".md" in recorded:
            status = RETIRED_MD
        elif recorded.strip().upper() in _PLACEHOLDERS:
            status = UNRECORDED
        else:
            status = UNRECORDED
    else:
        status = f"UNKNOWN_DECISION:{decision or '<empty>'}"

    priority = verdict.get("priority")
    return VerdictRow(
        idea_id=idea_id,
        decision=decision,
        status=status,
        recorded=recorded.replace("\n", " ")[:120],
        resolved_ids=ids,
        covering_tickets=covering,
        title=str(verdict.get("title") or "")[:80],
        priority=int(priority) if isinstance(priority, int) else None,
        module=verdict.get("module"),
        reviewed_at=str(verdict.get("reviewed_at") or ""),
    )


def reconcile(
    verdicts: Iterable[dict[str, Any]],
    tickets: Sequence[dict[str, Any]],
    *,
    ticket_source: str = "unknown",
    mirror: Sequence[dict[str, Any]] | None = None,
) -> ReconReport:
    """Grade every verdict and, when both ticket sources are present, report their drift."""
    ticket_list = list(tickets)
    known = frozenset(str(t.get("id", "")) for t in ticket_list if t.get("id"))
    rows = [classify_verdict(v, known, ticket_list) for v in verdicts]
    report = ReconReport(
        ticket_source=ticket_source,
        n_verdicts=len(rows),
        n_tickets=len(known),
        rows=rows,
    )
    if mirror is not None:
        mirror_ids = frozenset(str(t.get("id", "")) for t in mirror if t.get("id"))
        report.mirror_only = sorted(mirror_ids - known)
        report.bd_only = sorted(known - mirror_ids)
    return report


# ------------------------------------------------------------------ presentation


def _section(title: str, rows: Sequence[VerdictRow]) -> list[str]:
    if not rows:
        return [f"  {title}: none", ""]
    out = [f"  {title}: {len(rows)}"]
    for row in rows:
        label = row.title or row.recorded or "(no title recorded)"
        extra = ""
        if row.resolved_ids:
            extra = f"  recorded={','.join(row.resolved_ids)}"
        if row.covering_tickets:
            extra += f"  covered_by={','.join(row.covering_tickets)}"
        prio = f"P{row.priority}" if row.priority is not None else "P?"
        out.append(f"    - {row.idea_id}  {prio}  {row.reviewed_at[:10]:<10}  {label}{extra}")
    out.append("")
    return out


def format_report(report: ReconReport) -> str:
    """Human-readable report. Deterministic — safe to diff between runs."""
    lines = [
        "scout verdict <-> ticket reconciliation (qs-zn6a / qs-63hw)",
        "=" * 70,
        f"ticket source : {report.ticket_source}",
        f"verdicts      : {report.n_verdicts}",
        f"tickets known : {report.n_tickets}",
        f"counts        : {report.counts()}",
        "",
        "ACCEPT verdicts whose ticket record is broken (qs-zn6a):",
    ]
    lines += _section("GHOST — id recorded, no such ticket", report.by_status(GHOST))
    lines += _section("UNRECORDED — no id at all / placeholder", report.by_status(UNRECORDED))
    lines += _section(
        "RETIRED_MD — points at a retired markdown backlog", report.by_status(RETIRED_MD)
    )
    lines += _section(
        "RECOVERED — record still broken, but a ticket cites the verdict",
        report.by_status(RECOVERED),
    )
    lines += ["HOLD verdicts awaiting a human sentence (qs-63hw):"]
    lines += _section(
        "WOULD_BE_ACCEPT — blocked on infrastructure, not judgement",
        report.by_status(WOULD_BE_ACCEPT),
    )
    lines += _section("NEEDS_HUMAN — a real open question", report.by_status(NEEDS_HUMAN))
    if report.mirror_only or report.bd_only:
        lines += [
            "Mirror drift (research/backlog/tickets.jsonl vs bd):",
            f"  only in mirror : {len(report.mirror_only)}  {report.mirror_only[:12]}",
            f"  only in bd     : {len(report.bd_only)}  {report.bd_only[:12]}",
            "",
        ]
    lines += [
        "This script reports. It creates no ticket, mutates no ticket, and edits no verdict.",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument("--json", action="store_true", help="emit the report as JSON")
    parser.add_argument("--no-bd", action="store_true", help="force the tickets.jsonl mirror path")
    args = parser.parse_args(argv)

    verdicts = load_verdicts(args.repo)
    tickets, source, mirror = load_tickets(args.repo, prefer_bd=not args.no_bd)
    report = reconcile(verdicts, tickets, ticket_source=source, mirror=mirror)
    if args.json:
        print(json.dumps(asdict(report), ensure_ascii=False, indent=2))
    else:
        print(format_report(report))
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry
    raise SystemExit(main())
