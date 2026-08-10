"""Desk read-only projection — JSONL alerts + ledger → desk views.

Presentation (``quant.web.routers.desk``) depends on :class:`DeskProjection` only.
Path / JSONL / ledger details stay behind :class:`FileDeskProjection`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import pandas as pd

from quant.experiment.decay_monitor import DEFAULT_DECAY_ALERT_PATH
from quant.experiment.ledger import load_ledger, readable_ledger
from quant.experiment.ledger import scoreboard as build_scoreboard
from quant.experiment.report_card import ReportCard, report_card_from_row
from quant.risk.calibration_patrol import DEFAULT_CALIBRATION_ALERT_PATH

_DEFAULT_ROUTINE_ALERT_PATH = Path("research/ops/routine_alerts.jsonl")
# qs-ldg / ADR-0009: one seam resolves canonical(仓外) → git snapshot(云端) → legacy dir.
_DEFAULT_LEDGER_ROOT = readable_ledger()


@dataclass(frozen=True)
class DeskHealthSnapshot:
    """Aggregated 24h (or N-hour) alert health bar."""

    hours: int
    total: int
    by_kind: dict[str, int]
    by_level: dict[str, int]
    decay_path: str
    routine_path: str
    calibration_path: str = str(DEFAULT_CALIBRATION_ALERT_PATH)


@dataclass(frozen=True)
class DecayEvidence:
    """Latest DecayReport-shaped evidence for one book (from alert JSONL)."""

    book_id: str
    verdict: str
    who_loses: str
    next_action: str
    blocked_by: tuple[str, ...]
    decay_ratio: float | None = None
    source: str = "decay_alerts"


@dataclass(frozen=True)
class CalibrationEvidence:
    """Latest CalibrationReport-shaped evidence for one book (from alert JSONL)."""

    book_id: str
    verdict: str
    who_loses: str
    next_action: str
    blocked_by: tuple[str, ...]
    median_ratio: float | None = None
    frac_outside_band: float | None = None
    n_periods: int = 0
    family: str | None = None
    source: str = "calibration_alerts"


@runtime_checkable
class DeskProjection(Protocol):
    """Narrow read-only seam for the research desk."""

    def health(self, *, hours: int = 24) -> DeskHealthSnapshot: ...

    def decay(self, book_id: str) -> DecayEvidence: ...

    def calibration(self, book_id: str) -> CalibrationEvidence: ...

    def report_card(self, family: str) -> ReportCard: ...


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


def _finite_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if str(f).lower() == "nan":
        return None
    return f


def _decay_evidence_from_alert(row: dict[str, Any]) -> DecayEvidence:
    raw = row.get("data")
    data: dict[str, Any] = raw if isinstance(raw, dict) else {}
    blocked_raw = data.get("blocked_by", ())
    if isinstance(blocked_raw, str):
        blocked = tuple(x for x in blocked_raw.split(",") if x and x != "-")
    elif isinstance(blocked_raw, (list, tuple)):
        blocked = tuple(str(x) for x in blocked_raw)
    else:
        blocked = ()
    return DecayEvidence(
        book_id=str(data.get("book_id") or ""),
        verdict=str(data.get("verdict") or "warn"),
        who_loses=str(data.get("who_loses") or row.get("body") or ""),
        next_action=str(data.get("next_action") or ""),
        blocked_by=blocked,
        decay_ratio=_finite_or_none(data.get("decay_ratio")),
        source="decay_alerts",
    )


def _calibration_evidence_from_alert(row: dict[str, Any]) -> CalibrationEvidence:
    raw = row.get("data")
    data: dict[str, Any] = raw if isinstance(raw, dict) else {}
    blocked_raw = data.get("blocked_by", ())
    if isinstance(blocked_raw, str):
        blocked = tuple(x for x in blocked_raw.split(",") if x and x != "-")
    elif isinstance(blocked_raw, (list, tuple)):
        blocked = tuple(str(x) for x in blocked_raw)
    else:
        blocked = ()
    family_raw = data.get("family")
    family = str(family_raw) if family_raw not in (None, "") else None
    n_periods_raw = data.get("n_periods", 0)
    try:
        n_periods = int(n_periods_raw) if n_periods_raw is not None else 0
    except (TypeError, ValueError):
        n_periods = 0
    return CalibrationEvidence(
        book_id=str(data.get("book_id") or ""),
        verdict=str(data.get("verdict") or "warn"),
        who_loses=str(data.get("who_loses") or row.get("body") or ""),
        next_action=str(data.get("next_action") or ""),
        blocked_by=blocked,
        median_ratio=_finite_or_none(data.get("median_ratio")),
        frac_outside_band=_finite_or_none(data.get("frac_outside_band")),
        n_periods=n_periods,
        family=family,
        source="calibration_alerts",
    )


class FileDeskProjection:
    """Filesystem-backed :class:`DeskProjection` (decay/calibration/routine JSONL + ledger)."""

    def __init__(
        self,
        *,
        decay_alert_path: Path | None = None,
        calibration_alert_path: Path | None = None,
        routine_alert_path: Path | None = None,
        ledger_root: Path | None = None,
    ) -> None:
        self.decay_alert_path = decay_alert_path or DEFAULT_DECAY_ALERT_PATH
        self.calibration_alert_path = calibration_alert_path or DEFAULT_CALIBRATION_ALERT_PATH
        self.routine_alert_path = routine_alert_path or _DEFAULT_ROUTINE_ALERT_PATH
        self.ledger_root = ledger_root or _DEFAULT_LEDGER_ROOT

    def health(self, *, hours: int = 24) -> DeskHealthSnapshot:
        now = datetime.now(UTC)
        decay_all = _read_jsonl(self.decay_alert_path)
        calib_all = _read_jsonl(self.calibration_alert_path)
        routine_all = _read_jsonl(self.routine_alert_path)
        decay = [r for r in decay_all if _within_hours(r, hours=hours, now=now)]
        calib = [r for r in calib_all if _within_hours(r, hours=hours, now=now)]
        routine = [r for r in routine_all if _within_hours(r, hours=hours, now=now)]
        by_kind: dict[str, int] = {}
        for row in (*decay, *calib, *routine):
            kind = str(row.get("kind") or "unknown")
            by_kind[kind] = by_kind.get(kind, 0) + 1
        return DeskHealthSnapshot(
            hours=hours,
            total=len(decay) + len(calib) + len(routine),
            by_kind=by_kind,
            by_level=_level_counts([*decay, *calib, *routine]),
            decay_path=str(self.decay_alert_path),
            routine_path=str(self.routine_alert_path),
            calibration_path=str(self.calibration_alert_path),
        )

    def decay(self, book_id: str) -> DecayEvidence:
        rows = _read_jsonl(self.decay_alert_path)
        matches: list[dict[str, Any]] = []
        for row in rows:
            raw = row.get("data")
            data: dict[str, Any] = raw if isinstance(raw, dict) else {}
            if str(data.get("book_id", "")) == book_id:
                matches.append(row)
        if not matches:
            return DecayEvidence(
                book_id=book_id,
                verdict="warn",
                who_loses="no decay alert on file",
                next_action="no data — cannot evaluate",
                blocked_by=(),
                decay_ratio=None,
                source="empty",
            )
        return _decay_evidence_from_alert(matches[-1])

    def calibration(self, book_id: str) -> CalibrationEvidence:
        rows = _read_jsonl(self.calibration_alert_path)
        matches: list[dict[str, Any]] = []
        for row in rows:
            raw = row.get("data")
            data: dict[str, Any] = raw if isinstance(raw, dict) else {}
            if str(data.get("book_id", "")) == book_id:
                matches.append(row)
        if not matches:
            return CalibrationEvidence(
                book_id=book_id,
                verdict="warn",
                who_loses="no calibration alert on file",
                next_action="no data — cannot evaluate",
                blocked_by=(),
                median_ratio=None,
                frac_outside_band=None,
                n_periods=0,
                family=None,
                source="empty",
            )
        return _calibration_evidence_from_alert(matches[-1])

    def report_card(self, family: str) -> ReportCard:
        try:
            # Display seam (qs-e1nu.23): the card renders a family, it never charges one.
            ledger = load_ledger(self.ledger_root, tolerate_unreadable=True)
        except Exception:
            ledger = pd.DataFrame()
        if ledger.empty:
            return ReportCard(
                mechanism="(no ledger)",
                who_loses="empty ledger",
                n_trials=0,
                blocked_by=(),
                next_action="no data — cannot evaluate",
                family=family,
                verdict="",
            )
        try:
            board = build_scoreboard(ledger)
        except Exception:
            board = pd.DataFrame()
        if board.empty or "family" not in board.columns:
            return report_card_from_row({"family": family, "verdict": ""})
        hit = board[board["family"].astype(str) == family]
        if hit.empty:
            return ReportCard(
                mechanism="(family absent)",
                who_loses="family not on scoreboard",
                n_trials=0,
                blocked_by=(),
                next_action="inspect — family missing",
                family=family,
                verdict="",
            )
        return report_card_from_row(hit.iloc[0].to_dict())
