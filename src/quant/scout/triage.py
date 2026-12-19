"""Scout idea funnel: raw idea event log → AI-agent review → prioritised ticket / reject archive.

Design in ADR-0005. It solidifies the former "agent manually distils + lands" (steps 3 distil /
4 land in CLAUDE.md) into a pipeline of **a deterministic track + agent judgment**, reusing the
event-log / derived-projection principles of ADR-0004:

- **raw idea event log (write model)**: one idea, one immutable file `<root>/raw/<idea_id>.json`,
  ``idea_id`` = content-hash(source + natural key), **idempotent harvest** (re-fetching the same
  paper = same id = skipped). This fixes the per-day mutable single-file anti-pattern of
  :mod:`quant.scout.insights` (read-modify-write race).
- **triage verdict log (write model)**: one idea, one immutable verdict
  `<root>/verdicts/<idea_id>.json`. A reject also leaves a trace (looked at, said no, why) —
  audit + no repeat review.
- **triage-queue (derived projection / read model)**: raw minus verdicts as a set difference =
  "ideas not yet reviewed".
- **projection exit**: accept → bd ticket (with the priority the agent decided, not a hard-coded
  2; ``idea_id`` goes in ``--external-ref`` to trace back to the raw event); reject/hold → only
  the verdict archive is kept.

**Python provides the track + idempotent verbs, the agent provides judgment**: harvest /
triage-queue / apply-verdict are deterministic and testable; the middle part, "score against the
rubric, decide priority, accept/reject", is done by a (scheduled) agent.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, cast

from loguru import logger

from quant.core.io import atomic_write_json
from quant.scout.backlog import (
    BACKLOG_MODULES,
    BeadsUnavailableError,
    Runner,
    _bd_executable,
    _bd_runner,
)
from quant.scout.insights import classify
from quant.scout.models import ArxivPaper, GitHubRepo, SocialPost, VideoItem

_DEFAULT_ROOT = Path("research/ideas")
_DECISIONS = ("accept", "reject", "hold")


def _idea_id(source: str, natural_key: str) -> str:
    """Content-hash id: constant for the same source + natural key, independent of "when it was fetched" → idempotent harvest."""
    return hashlib.sha1(f"{source}:{natural_key}".encode()).hexdigest()[:12]


@dataclass(frozen=True, slots=True)
class RawIdea:
    """A normalised raw idea (one shape across scout sources), the record unit of the raw event log."""

    idea_id: str
    source: str  # "arxiv" | "github" | "video" | "xhs" | "x"
    title: str
    url: str
    summary: str
    bucket: str  # six-bucket heuristic methodology bucket (hint; the real archiving is the agent verdict, not decided by keywords)
    harvested_at: str
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_arxiv(cls, paper: ArxivPaper, *, harvested_at: str = "") -> RawIdea:
        return cls(
            idea_id=_idea_id("arxiv", paper.arxiv_id),
            source="arxiv",
            title=paper.title,
            url=paper.url,
            summary=paper.summary,
            bucket=classify(paper.title, paper.summary),
            harvested_at=harvested_at,
            raw=paper.to_dict(),
        )

    @classmethod
    def from_repo(cls, repo: GitHubRepo, *, harvested_at: str = "") -> RawIdea:
        return cls(
            idea_id=_idea_id("github", repo.full_name),
            source="github",
            title=repo.full_name,
            url=repo.url,
            summary=repo.description,
            bucket=classify(repo.full_name, repo.description),
            harvested_at=harvested_at,
            raw=repo.to_dict(),
        )

    @classmethod
    def from_video(cls, video: VideoItem, *, harvested_at: str = "") -> RawIdea:
        return cls(
            idea_id=_idea_id("video", video.video_id),
            source="video",
            title=video.title,
            url=video.url,
            summary=video.description,
            bucket=classify(video.title, video.description),
            harvested_at=harvested_at,
            raw=video.to_dict(),
        )

    @classmethod
    def from_social(cls, post: SocialPost, *, harvested_at: str = "") -> RawIdea:
        return cls(
            idea_id=_idea_id(post.platform, post.post_id),
            source=post.platform,
            title=post.title or post.text[:80],
            url=post.url,
            summary=post.text,
            bucket=classify(post.title, post.text),
            harvested_at=harvested_at,
            raw=post.to_dict(),
        )


@dataclass(frozen=True, slots=True)
class Verdict:
    """The agent's review verdict on one idea, the record unit of the triage verdict log."""

    idea_id: str
    decision: str  # "accept" | "reject" | "hold"
    rationale: str
    priority: int | None = None  # 0-4 (0 highest), required for accept
    module: str | None = None  # backlog module, required for accept
    title: str = ""  # ticket title (accept)
    reviewer: str = "agent"
    reviewed_at: str = ""
    ticket_id: str = ""  # backfilled after accept lands in bd

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """Atomic write to disk (tmp + os.replace), mirroring the parallel-safe write of ledger.record."""
    atomic_write_json(path, payload, indent=2)


def _read_json_object(path: Path) -> dict[str, Any] | None:
    """Read a sidecar that should be a JSON object; missing or corrupt (half-written) always returns None.

    Corrupt counts as absent: reconcile recomputes and atomically rewrites, so states historically
    stuck on a truncated JSON self-heal.
    """
    if not path.exists():
        return None
    try:
        loaded = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        logger.warning(
            "triage: sidecar {} corrupt/truncated, treated as absent and rewritten", path
        )
        return None
    if not isinstance(loaded, dict):
        logger.warning(
            "triage: sidecar {} is not a JSON object, treated as absent and rewritten", path
        )
        return None
    return cast(dict[str, Any], loaded)


def _write_once_json(path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """Write a sidecar exactly once; if another run won, return the existing record.

    The write goes through :func:`_atomic_write_json` (tmp + os.replace) — a bare ``open("x")``
    that crashes halfway leaves truncated JSON, which would permanently block every later reconcile.
    """
    existing = _read_json_object(path)
    if existing is not None:
        return existing
    _atomic_write_json(path, payload)
    return payload


def record_raw_idea(idea: RawIdea, *, root: Path | None = None) -> Path:
    """Append one idea to the raw event log. **write-once**: if it already exists it is not overwritten (immutable)."""
    root = Path(root) if root is not None else _DEFAULT_ROOT
    path = root / "raw" / f"{idea.idea_id}.json"
    if path.exists():
        return path  # one idea, one immutable file — idempotent, re-harvest neither duplicates nor overwrites
    _atomic_write_json(path, idea.to_dict())
    return path


def load_raw_ideas(*, root: Path | None = None) -> list[dict[str, Any]]:
    root = Path(root) if root is not None else _DEFAULT_ROOT
    raw_dir = root / "raw"
    if not raw_dir.exists():
        return []
    out = [json.loads(p.read_text()) for p in raw_dir.glob("*.json")]
    out.sort(key=lambda d: (str(d.get("harvested_at", "")), str(d.get("idea_id", ""))))
    return out


def record_verdict(verdict: Verdict, *, root: Path | None = None) -> Path:
    """Append one verdict to the triage verdict log. **write-once**: an already-judged idea is not overwritten."""
    root = Path(root) if root is not None else _DEFAULT_ROOT
    path = root / "verdicts" / f"{verdict.idea_id}.json"
    if path.exists():
        return path
    _atomic_write_json(path, verdict.to_dict())
    return path


def load_verdicts(*, root: Path | None = None) -> dict[str, dict[str, Any]]:
    root = Path(root) if root is not None else _DEFAULT_ROOT
    v_dir = root / "verdicts"
    if not v_dir.exists():
        return {}
    out: dict[str, dict[str, Any]] = {}
    for p in v_dir.glob("*.json"):
        rec = json.loads(p.read_text())
        out[str(rec["idea_id"])] = rec
    return out


def triage_queue(*, root: Path | None = None) -> list[dict[str, Any]]:
    """Derived projection: raw ideas not yet reviewed (raw minus verdicts, a set difference). For the agent to consume."""
    seen = set(load_verdicts(root=root))
    return [idea for idea in load_raw_ideas(root=root) if str(idea["idea_id"]) not in seen]


def _triage_actor(verdict: Verdict) -> str:
    """Stable created_by for triage-filed tickets (overridable via BEADS_ACTOR)."""
    reviewer = (verdict.reviewer or "agent").strip() or "agent"
    return f"scout-triage:{reviewer}"


def _bd_create_args(verdict: Verdict, *, external_ref: str) -> list[str]:
    module = verdict.module
    if module not in BACKLOG_MODULES:
        raise ValueError(f"unknown backlog module {module!r}; expected one of {BACKLOG_MODULES}")
    if verdict.priority is None:
        raise ValueError("accept verdict must carry a priority (0-4)")
    desc = (
        f"{verdict.rationale}\n\n"
        f"Source: scout auto-mining · raw idea {verdict.idea_id} · reviewed {verdict.reviewed_at}\n"
        f"module: {module}\n"
        f"reviewer: {verdict.reviewer}"
    )
    return [
        "create",
        verdict.title,
        "-p",
        str(verdict.priority),
        "-d",
        desc,
        "-l",
        f"module:{module},type:research,origin:scout",
        "--external-ref",
        external_ref,
    ]


def _bd_rows(runner: Runner) -> list[dict[str, Any]]:
    rows = json.loads(runner(["list", "--json"]) or "[]")
    if not isinstance(rows, list):
        raise ValueError("bd list --json must return a list")
    return [row for row in rows if isinstance(row, dict)]


def _external_refs(row: dict[str, Any]) -> set[str]:
    refs: set[str] = set()
    for key in ("external_ref", "externalRef", "external-ref"):
        value = row.get(key)
        if isinstance(value, str) and value:
            refs.add(value)
    for key in ("external_refs", "externalRefs"):
        value = row.get(key)
        if isinstance(value, list):
            refs.update(str(v) for v in value if v)
    return refs


def _matching_bd_id(
    rows: list[dict[str, Any]], *, title: str, external_refs: set[str]
) -> str | None:
    for row in rows:
        row_id = row.get("id")
        if not row_id:
            continue
        if row.get("title") == title:
            return str(row_id)
        if _external_refs(row) & external_refs:
            return str(row_id)
    return None


def _verdict_from_record(record: dict[str, Any]) -> Verdict:
    priority_raw = record.get("priority")
    priority = int(priority_raw) if priority_raw is not None else None
    module_raw = record.get("module")
    module = str(module_raw) if module_raw is not None else None
    return Verdict(
        idea_id=str(record.get("idea_id", "")),
        decision=str(record.get("decision", "")),
        rationale=str(record.get("rationale", "")),
        priority=priority,
        module=module,
        title=str(record.get("title", "")),
        reviewer=str(record.get("reviewer", "agent")),
        reviewed_at=str(record.get("reviewed_at", "")),
        ticket_id=str(record.get("ticket_id", "")),
    )


def _file_bd_ticket(verdict: Verdict, *, root: Path | None, runner: Runner | None) -> str:
    """accept verdict → beads ticket. priority comes from the verdict; idea_id is the external-ref for tracing back.

    Idempotent by title (mirrors :func:`quant.scout.backlog.file_ticket`); raises
    :class:`BeadsUnavailableError` when ``bd`` is absent (the md channel is retired).
    """
    del root  # reserved for future local fixtures; tickets go to beads only
    module = verdict.module
    if module not in BACKLOG_MODULES:
        raise ValueError(f"unknown backlog module {module!r}; expected one of {BACKLOG_MODULES}")
    if verdict.priority is None:
        raise ValueError("accept verdict must carry a priority (0-4)")
    if runner is None:
        if _bd_executable() is None:
            raise BeadsUnavailableError(
                "bd is not available; install beads and retry "
                "(open work SoT is beads only — research/backlog/*.md is retired)"
            )

        def _default_runner(args: list[str]) -> str:
            return _bd_runner(args, actor=_triage_actor(verdict))

        runner = _default_runner
    existing = _bd_rows(runner)
    for row in existing:
        if row.get("title") == verdict.title:
            return str(row.get("id", ""))
    return runner(_bd_create_args(verdict, external_ref=verdict.idea_id))


def reconcile_md_fallbacks(
    *,
    root: Path | None = None,
    runner: Runner | None = None,
) -> list[dict[str, Any]]:
    """Backfill accept verdicts that fell through to legacy ``*.md`` backlog files.

    Verdict files remain write-once. Each backfilled mapping is recorded under
    ``<root>/reconcile/<idea_id>.json`` so repeated runs do not edit verdicts or
    create duplicate beads tickets.
    """
    root_path = Path(root) if root is not None else _DEFAULT_ROOT
    if runner is None:
        if _bd_executable() is None:
            raise FileNotFoundError("bd is not available; cannot reconcile md fallbacks")

        def _default_runner(args: list[str]) -> str:
            # list/create share one runner; create gets actor from BEADS_ACTOR or scout-triage
            return _bd_runner(args, actor="scout-triage:reconcile")

        runner = _default_runner

    verdicts = load_verdicts(root=root_path)
    fallback_records = [
        record
        for _, record in sorted(verdicts.items())
        if record.get("decision") == "accept" and str(record.get("ticket_id", "")).endswith(".md")
    ]
    if not fallback_records:
        return []

    existing = _bd_rows(runner)
    reconciled: list[dict[str, Any]] = []
    for record in fallback_records:
        verdict = _verdict_from_record(record)
        sidecar = root_path / "reconcile" / f"{verdict.idea_id}.json"
        sidecar_record = _read_json_object(
            sidecar
        )  # a corrupt sidecar counts as absent: recompute + rewrite
        if sidecar_record is not None:
            reconciled.append(sidecar_record)
            continue

        external_ref = f"idea:{verdict.idea_id}"
        bd_ticket_id = _matching_bd_id(
            existing,
            title=verdict.title,
            external_refs={external_ref, verdict.idea_id},
        )
        if bd_ticket_id is None:
            bd_ticket_id = runner(_bd_create_args(verdict, external_ref=external_ref))
            existing.append(
                {
                    "id": bd_ticket_id,
                    "title": verdict.title,
                    "external_ref": external_ref,
                }
            )

        mapping = {
            "idea_id": verdict.idea_id,
            "md_ticket_id": verdict.ticket_id,
            "bd_ticket_id": bd_ticket_id,
            "title": verdict.title,
            "module": verdict.module,
            "priority": verdict.priority,
            "external_ref": external_ref,
        }
        reconciled.append(_write_once_json(sidecar, mapping))
    return reconciled


def apply_verdict(
    verdict: Verdict,
    *,
    root: Path | None = None,
    runner: Runner | None = None,
) -> str:
    """Record the verdict and project the exit: accept→bd ticket; reject/hold→only the verdict archive.

    Idempotent: one idea is judged only once — if already judged, its ticket_id is returned
    directly and no ticket is created again.
    Returns the ticket id (accept) or "" (reject/hold).

    Contract (fail loud, never silently swallow a ticket): ``decision`` must be accept|reject|hold
    — a misspelled decision treated as "not accept" and silently archived would quietly drop an
    idea that should have become a ticket; accept must carry a non-empty title (priority /
    module are validated by :func:`_file_bd_ticket`).
    """
    if verdict.decision not in _DECISIONS:
        raise ValueError(f"unknown decision {verdict.decision!r}; expected one of {_DECISIONS}")
    if verdict.decision == "accept" and not verdict.title.strip():
        raise ValueError("accept verdict must carry a non-empty title")
    existing = load_verdicts(root=root)
    if verdict.idea_id in existing:
        return str(existing[verdict.idea_id].get("ticket_id", ""))
    ticket_id = ""
    if verdict.decision == "accept":
        ticket_id = _file_bd_ticket(verdict, root=root, runner=runner)
    record_verdict(replace(verdict, ticket_id=ticket_id), root=root)
    return ticket_id
