"""Research-OS funnel projection -- triage depth / latest jungle·queue runs / promote counts.

Read-only: consumes the ADR-0005 ideas event log, the ``research/aj_*.json`` jungle artifacts,
and ledger promotion / ``aq_*`` rows. A missing directory or empty state degrades to zero
counts with 200, never 500.

**No second write path**: this router neither imports nor calls ``apply_verdict`` /
``promote`` / ``run_queue`` / ``record_raw_idea``. The desk still only manages decay;
insights still refuses to file tickets.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import APIRouter, Query

from quant.experiment.ledger import LedgerRoot, load_ledger, readable_ledger
from quant.scout.triage import load_raw_ideas, load_verdicts, triage_queue
from quant.web.schemas import (
    PromoteFunnelView,
    RecentRunView,
    ResearchOsResponse,
    TriageDepthView,
)

router = APIRouter()

# Module-level so tests can point at tmp fixtures (mirrors desk / insights).
_IDEAS_ROOT = Path("research/ideas")
_JUNGLE_DIR = Path("research")
# qs-e1nu.9: the SAME seam the scoreboard / factor-catalog routers use — canonical
# ($QUANT_LEDGER) -> git snapshot -> the pre-ADR-0009 in-repo directory. This one was left on
# the bare literal, so the promote funnel counted zero on every machine whose ledger had
# already moved out of the worktree, while the scoreboard next to it counted the real rows.
_LEDGER_ROOT: LedgerRoot | Path = readable_ledger()

_EMPTY_PROMOTE = PromoteFunnelView(candidates=0, research_pass=0, research_reject=0, confirmed=0)


def _triage_depth() -> TriageDepthView:
    try:
        raw = load_raw_ideas(root=_IDEAS_ROOT)
        verdicts = load_verdicts(root=_IDEAS_ROOT)
        pending = triage_queue(root=_IDEAS_ROOT)
    except Exception:
        return TriageDepthView(
            queue_depth=0,
            raw_count=0,
            verdict_count=0,
            verdicts_by_decision={},
        )
    by_decision: dict[str, int] = {}
    for rec in verdicts.values():
        key = str(rec.get("decision") or "unknown")
        by_decision[key] = by_decision.get(key, 0) + 1
    return TriageDepthView(
        queue_depth=len(pending),
        raw_count=len(raw),
        verdict_count=len(verdicts),
        verdicts_by_decision=by_decision,
    )


def _read_jungle_json(path: Path) -> dict[str, Any] | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return raw if isinstance(raw, dict) else None


def _jungle_runs(*, limit: int) -> list[RecentRunView]:
    if not _JUNGLE_DIR.is_dir():
        return []
    paths = sorted(
        _JUNGLE_DIR.glob("aj_*.json"),
        key=lambda p: p.stat().st_mtime if p.is_file() else 0.0,
        reverse=True,
    )
    out: list[RecentRunView] = []
    for path in paths[:limit]:
        data = _read_jungle_json(path)
        if data is None:
            continue
        gated = data.get("gated")
        rows = gated if isinstance(gated, list) else []
        pass_n = sum(1 for g in rows if isinstance(g, dict) and str(g.get("verdict")) == "PASS")
        reject_n = sum(1 for g in rows if isinstance(g, dict) and str(g.get("verdict")) == "REJECT")
        out.append(
            RecentRunView(
                kind="jungle",
                label=path.stem,
                family=str(data.get("market") or ""),
                verdict="",
                pass_count=pass_n,
                reject_count=reject_n,
                path=str(path),
            )
        )
    return out


def _safe_ledger() -> pd.DataFrame:
    try:
        # Display seam (qs-e1nu.23) — see quant.experiment.ledger.load_ledger.
        return load_ledger(_LEDGER_ROOT, tolerate_unreadable=True)
    except Exception:
        return pd.DataFrame()


def _queue_runs(ledger: pd.DataFrame, *, limit: int) -> list[RecentRunView]:
    if ledger.empty or "family" not in ledger.columns:
        return []
    aq = ledger[ledger["family"].astype(str).str.startswith("aq_")].copy()
    if aq.empty:
        return []
    # Newest-ish: parquet filenames aren't ordered in the frame; reverse row order is fine
    # for a projection (tests pin exact fixture rows).
    aq = aq.iloc[::-1]
    out: list[RecentRunView] = []
    for _, row in aq.head(limit).iterrows():
        out.append(
            RecentRunView(
                kind="queue",
                label=str(row.get("exp_id") or ""),
                family=str(row.get("family") or ""),
                verdict=str(row.get("verdict") or ""),
                pass_count=1 if str(row.get("verdict")) == "PASS" else 0,
                reject_count=1 if str(row.get("verdict")) == "REJECT" else 0,
                path="",
            )
        )
    return out


def _promote_funnel(ledger: pd.DataFrame) -> PromoteFunnelView:
    if ledger.empty or "family" not in ledger.columns:
        return _EMPTY_PROMOTE
    promo = ledger[ledger["family"].astype(str) == "promotion"]
    if promo.empty:
        return _EMPTY_PROMOTE
    verdicts = promo["verdict"].astype(str) if "verdict" in promo.columns else pd.Series(dtype=str)
    exp_ids = promo["exp_id"].astype(str) if "exp_id" in promo.columns else pd.Series(dtype=str)
    return PromoteFunnelView(
        candidates=len(promo),
        research_pass=int((verdicts == "PASS").sum()),
        research_reject=int((verdicts == "REJECT").sum()),
        # Durable dual-gate mark on ledger: ``*_confirmed`` exp_id (research-only
        # survivors stay ``*_research``). No promote() re-run in the request path.
        confirmed=int(exp_ids.str.endswith("_confirmed").sum()),
    )


@router.get("/research-os", response_model=ResearchOsResponse)
def research_os_report(
    recent_limit: int = Query(default=10, ge=1, le=50),
) -> ResearchOsResponse:
    """Triage queue depth + recent jungle/queue runs + promote funnel counts."""
    triage = _triage_depth()
    ledger = _safe_ledger()
    jungle = _jungle_runs(limit=recent_limit)
    queue = _queue_runs(ledger, limit=recent_limit)
    # Jungle artifacts first (mtime-sorted), then queue rows — stable for empty+fixture tests.
    recent = [*jungle, *queue][:recent_limit]
    return ResearchOsResponse(
        triage=triage,
        recent_runs=recent,
        promote=_promote_funnel(ledger),
    )
