"""Research-desk routes — thin HTTP over :class:`~quant.experiment.desk_projection.DeskProjection`.

Never re-runs :class:`~quant.experiment.decay_monitor.DefaultDecayMonitor` or
:class:`~quant.risk.calibration_patrol.DefaultCalibrationMonitor` in the request
path (CONTEXT.md: desk eats projections). Missing files degrade to empty 200.
Path / JSONL / ledger details live in the projection adapter, not here.
"""

from __future__ import annotations

from fastapi import APIRouter, Query

from quant.experiment.desk_projection import DeskProjection, FileDeskProjection
from quant.web.schemas import (
    CalibrationReportView,
    DecayReportView,
    DeskHealthResponse,
    ReportCardView,
)

router = APIRouter()

# Tests swap this module attribute with a FileDeskProjection(tmp paths=…).
_projection: DeskProjection = FileDeskProjection()


@router.get("/desk/health", response_model=DeskHealthResponse)
def desk_health(hours: int = Query(default=24, ge=1, le=168)) -> DeskHealthResponse:
    """24h health bar: aggregate decay + calibration + routine alert trails via DeskProjection."""
    snap = _projection.health(hours=hours)
    return DeskHealthResponse(
        hours=snap.hours,
        total=snap.total,
        by_kind=snap.by_kind,
        by_level=snap.by_level,
        decay_path=snap.decay_path,
        routine_path=snap.routine_path,
        calibration_path=snap.calibration_path,
    )


@router.get("/desk/decay", response_model=DecayReportView)
def desk_decay(book_id: str = Query(..., min_length=1)) -> DecayReportView:
    """Latest DecayReport projection for ``book_id`` (alert JSONL via adapter)."""
    ev = _projection.decay(book_id)
    return DecayReportView(
        book_id=ev.book_id,
        verdict=ev.verdict,
        who_loses=ev.who_loses,
        next_action=ev.next_action,
        blocked_by=list(ev.blocked_by),
        decay_ratio=ev.decay_ratio,
        source=ev.source,
    )


@router.get("/desk/calibration", response_model=CalibrationReportView)
def desk_calibration(book_id: str = Query(..., min_length=1)) -> CalibrationReportView:
    """Latest CalibrationReport projection for ``book_id`` (alert JSONL via adapter)."""
    ev = _projection.calibration(book_id)
    return CalibrationReportView(
        book_id=ev.book_id,
        verdict=ev.verdict,
        who_loses=ev.who_loses,
        next_action=ev.next_action,
        blocked_by=list(ev.blocked_by),
        median_ratio=ev.median_ratio,
        frac_outside_band=ev.frac_outside_band,
        n_periods=ev.n_periods,
        family=ev.family,
        source=ev.source,
    )


@router.get("/desk/report-card", response_model=ReportCardView)
def desk_report_card(family: str = Query(..., min_length=1)) -> ReportCardView:
    """ReportCard for a family — best scoreboard row, fields aligned with DecayReport."""
    card = _projection.report_card(family)
    return ReportCardView.model_validate(card.as_dict())
