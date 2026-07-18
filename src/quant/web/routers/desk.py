"""Research-desk projections — DecayReport evidence + 24h alert health + ReportCard.

Reads committed / local JSONL alert trails and ledger rows. Never re-runs
:class:`~quant.experiment.decay_monitor.DefaultDecayMonitor` in the request path
(CONTEXT.md: desk eats projections). Missing files degrade to empty 200.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import APIRouter, Query

from quant.experiment.decay_monitor import DEFAULT_DECAY_ALERT_PATH
from quant.experiment.ledger import load_ledger
from quant.experiment.ledger import scoreboard as build_scoreboard
from quant.experiment.report_card import ReportCard, report_card_from_row
from quant.web.schemas import (
    DecayReportView,
    DeskHealthResponse,
    ReportCardView,
)

router = APIRouter()

# Path constants duplicated (not imported from scheduler.daily) so the web app
# does not pull Prefect into OpenAPI / light CI extras.
_DECAY_ALERT_PATH = DEFAULT_DECAY_ALERT_PATH
_ROUTINE_ALERT_PATH = Path("research/ops/routine_alerts.jsonl")
_LEDGER_ROOT = Path("research/ledger")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def _parse_ts(row: dict[str, Any]) -> datetime | None:
    raw = row.get("ts")
    if raw is None and isinstance(row.get("data"), dict):
        raw = row["data"].get("ts")
    if raw is None:
        return None
    try:
        ts = pd.Timestamp(raw)
    except (TypeError, ValueError):
        return None
    aware = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
    return aware.to_pydatetime()  # type: ignore[no-any-return]


def _within_hours(row: dict[str, Any], *, hours: int, now: datetime) -> bool:
    """Lines without ``ts`` count as in-window (legacy files) so the bar is not empty."""
    ts = _parse_ts(row)
    if ts is None:
        return True
    return ts >= now - timedelta(hours=hours)


def _level_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"info": 0, "warn": 0, "error": 0, "other": 0}
    for row in rows:
        level = str(row.get("level", "info")).lower()
        if level in counts:
            counts[level] += 1
        else:
            counts["other"] += 1
    return counts


@router.get("/desk/health", response_model=DeskHealthResponse)
def desk_health(hours: int = Query(default=24, ge=1, le=168)) -> DeskHealthResponse:
    """24h health bar: aggregate ``decay_alerts.jsonl`` + ``routine_alerts.jsonl``."""
    now = datetime.now(UTC)
    decay_all = _read_jsonl(_DECAY_ALERT_PATH)
    routine_all = _read_jsonl(_ROUTINE_ALERT_PATH)
    decay = [r for r in decay_all if _within_hours(r, hours=hours, now=now)]
    routine = [r for r in routine_all if _within_hours(r, hours=hours, now=now)]
    by_kind: dict[str, int] = {}
    for row in (*decay, *routine):
        kind = str(row.get("kind") or "unknown")
        by_kind[kind] = by_kind.get(kind, 0) + 1
    merged_levels = _level_counts([*decay, *routine])
    return DeskHealthResponse(
        hours=hours,
        total=len(decay) + len(routine),
        by_kind=by_kind,
        by_level=merged_levels,
        decay_path=str(_DECAY_ALERT_PATH),
        routine_path=str(_ROUTINE_ALERT_PATH),
    )


def _decay_view_from_alert(row: dict[str, Any]) -> DecayReportView:
    raw = row.get("data")
    data: dict[str, Any] = raw if isinstance(raw, dict) else {}
    blocked_raw = data.get("blocked_by", ())
    if isinstance(blocked_raw, str):
        blocked = tuple(x for x in blocked_raw.split(",") if x and x != "-")
    elif isinstance(blocked_raw, (list, tuple)):
        blocked = tuple(str(x) for x in blocked_raw)
    else:
        blocked = ()
    return DecayReportView(
        book_id=str(data.get("book_id") or ""),
        verdict=str(data.get("verdict") or "warn"),
        who_loses=str(data.get("who_loses") or row.get("body") or ""),
        next_action=str(data.get("next_action") or ""),
        blocked_by=list(blocked),
        decay_ratio=(
            float(data["decay_ratio"])
            if data.get("decay_ratio") is not None and str(data.get("decay_ratio")).lower() != "nan"
            else None
        ),
        source="decay_alerts",
    )


@router.get("/desk/decay", response_model=DecayReportView)
def desk_decay(book_id: str = Query(..., min_length=1)) -> DecayReportView:
    """Latest DecayReport projection for ``book_id`` from ``decay_alerts.jsonl``."""
    rows = _read_jsonl(_DECAY_ALERT_PATH)
    matches: list[dict[str, Any]] = []
    for row in rows:
        raw = row.get("data")
        data: dict[str, Any] = raw if isinstance(raw, dict) else {}
        if str(data.get("book_id", "")) == book_id:
            matches.append(row)
    if not matches:
        return DecayReportView(
            book_id=book_id,
            verdict="warn",
            who_loses="no decay alert on file",
            next_action="no data — cannot evaluate",
            blocked_by=[],
            decay_ratio=None,
            source="empty",
        )
    return _decay_view_from_alert(matches[-1])


def _safe_ledger() -> pd.DataFrame:
    try:
        return load_ledger(_LEDGER_ROOT)
    except Exception:
        return pd.DataFrame()


@router.get("/desk/report-card", response_model=ReportCardView)
def desk_report_card(family: str = Query(..., min_length=1)) -> ReportCardView:
    """ReportCard for a family — best scoreboard row, fields aligned with DecayReport."""
    ledger = _safe_ledger()
    if ledger.empty:
        card = ReportCard(
            mechanism="(no ledger)",
            who_loses="empty ledger",
            n_trials=0,
            blocked_by=(),
            next_action="no data — cannot evaluate",
            family=family,
            verdict="",
        )
        return ReportCardView.model_validate(card.as_dict())
    try:
        board = build_scoreboard(ledger)
    except Exception:
        board = pd.DataFrame()
    if board.empty or "family" not in board.columns:
        card = report_card_from_row({"family": family, "verdict": ""})
        return ReportCardView.model_validate(card.as_dict())
    hit = board[board["family"].astype(str) == family]
    if hit.empty:
        card = ReportCard(
            mechanism="(family absent)",
            who_loses="family not on scoreboard",
            n_trials=0,
            blocked_by=(),
            next_action="inspect — family missing",
            family=family,
            verdict="",
        )
        return ReportCardView.model_validate(card.as_dict())
    row = hit.iloc[0].to_dict()
    card = report_card_from_row(row)
    return ReportCardView.model_validate(card.as_dict())
