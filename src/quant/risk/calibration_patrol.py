"""Predicted↔realized risk-calibration patrol (G3.5 / qs-1yp.8).

Wraps :mod:`quant.risk.calibration` into a DecayMonitor-shaped deep module:
``evaluate → CalibrationReport`` shared by daily patrol / notify / desk projection.

Zero new math — only composes :func:`~quant.risk.calibration.predicted_vs_realized`
and :func:`~quant.risk.calibration.calibration_summary` into an alertable verdict.
Callers feed panels (no ``DataSource`` pull here).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol, cast, runtime_checkable

import pandas as pd

from quant.notify import (
    FileSink,
    Level,
    Notification,
    NotificationManager,
)
from quant.risk.calibration import calibration_summary, predicted_vs_realized

Verdict = Literal["ok", "warn", "fail"]

DEFAULT_CALIBRATION_ALERT_PATH = Path("research/ops/calibration_alerts.jsonl")
DEFAULT_BAND: tuple[float, float] = (0.7, 1.3)
DEFAULT_FAIL_FRAC = 0.5


@dataclass(frozen=True)
class CalibrationReport:
    """One book's predicted↔realized calibration snapshot for patrol / desk / notify."""

    book_id: str
    verdict: Verdict
    median_ratio: float
    mean_ratio: float
    frac_outside_band: float
    n_periods: int
    n_outside_band: int
    band: tuple[float, float]
    who_loses: str
    blocked_by: tuple[str, ...]
    next_action: str
    family: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class CalibrationMonitor(Protocol):
    """Narrow seam: panels in → :class:`CalibrationReport` out."""

    def evaluate(
        self,
        *,
        book_id: str,
        returns: pd.DataFrame,
        exposures: Mapping[str, pd.DataFrame],
        weights: pd.DataFrame,
        window: int = 21,
        min_train: int = 252,
        method: str = "ols",
        band: tuple[float, float] = DEFAULT_BAND,
        fail_frac: float = DEFAULT_FAIL_FRAC,
        family: str | None = None,
    ) -> CalibrationReport: ...


def evaluate_from_table(
    book_id: str,
    table: pd.DataFrame,
    *,
    band: tuple[float, float] = DEFAULT_BAND,
    fail_frac: float = DEFAULT_FAIL_FRAC,
    family: str | None = None,
) -> CalibrationReport:
    """Pure verdict from a :func:`~quant.risk.calibration.predicted_vs_realized` table."""
    summary = calibration_summary(table, band=band)
    n = int(cast(Any, summary["n_periods"]))
    median = float(cast(Any, summary["median_ratio"]))
    mean = float(cast(Any, summary["mean_ratio"]))
    frac = float(cast(Any, summary["frac_outside_band"]))
    n_out = int(cast(Any, summary["n_outside_band"]))
    lo, hi = band

    if n == 0:
        return CalibrationReport(
            book_id=book_id,
            verdict="warn",
            median_ratio=median,
            mean_ratio=mean,
            frac_outside_band=frac,
            n_periods=0,
            n_outside_band=0,
            band=band,
            who_loses="insufficient history for calibration",
            blocked_by=("insufficient_history",),
            next_action="widen history before trusting calibration",
            family=family,
            detail={"summary": summary},
        )

    blocked: list[str] = []
    if median < lo or median > hi:
        blocked.append("median_ratio")
    if frac >= fail_frac:
        blocked.append("frac_outside_band")

    if blocked:
        if median > hi:
            who = f"risk model understates vol (median ratio={median:.2f})"
        elif median < lo:
            who = f"risk model overstates vol (median ratio={median:.2f})"
        else:
            who = f"calibration drift (frac outside band={frac:.2f})"
        return CalibrationReport(
            book_id=book_id,
            verdict="fail",
            median_ratio=median,
            mean_ratio=mean,
            frac_outside_band=frac,
            n_periods=n,
            n_outside_band=n_out,
            band=band,
            who_loses=who,
            blocked_by=tuple(blocked),
            next_action="inspect FactorModel / propose_transient_factor (F5)",
            family=family,
            detail={"summary": summary},
        )

    if n_out > 0:
        return CalibrationReport(
            book_id=book_id,
            verdict="warn",
            median_ratio=median,
            mean_ratio=mean,
            frac_outside_band=frac,
            n_periods=n,
            n_outside_band=n_out,
            band=band,
            who_loses=f"{n_out} periods outside band [{lo}, {hi}]",
            blocked_by=("outside_band",),
            next_action="monitor — ratio drifting",
            family=family,
            detail={"summary": summary},
        )

    return CalibrationReport(
        book_id=book_id,
        verdict="ok",
        median_ratio=median,
        mean_ratio=mean,
        frac_outside_band=frac,
        n_periods=n,
        n_outside_band=0,
        band=band,
        who_loses="calibration within band",
        blocked_by=(),
        next_action="OK — continue track",
        family=family,
        detail={"summary": summary},
    )


class DefaultCalibrationMonitor:
    """Compose :func:`predicted_vs_realized` + :func:`evaluate_from_table`."""

    def evaluate(
        self,
        *,
        book_id: str,
        returns: pd.DataFrame,
        exposures: Mapping[str, pd.DataFrame],
        weights: pd.DataFrame,
        window: int = 21,
        min_train: int = 252,
        method: str = "ols",
        band: tuple[float, float] = DEFAULT_BAND,
        fail_frac: float = DEFAULT_FAIL_FRAC,
        family: str | None = None,
    ) -> CalibrationReport:
        table = predicted_vs_realized(
            returns,
            exposures,
            weights,
            window=window,
            min_train=min_train,
            method=method,
        )
        return evaluate_from_table(book_id, table, band=band, fail_frac=fail_frac, family=family)


_VERDICT_LEVEL: dict[Verdict, Level] = {
    "ok": Level.INFO,
    "warn": Level.WARN,
    "fail": Level.ERROR,
}


def calibration_notification(report: CalibrationReport) -> Notification:
    """Map :class:`CalibrationReport` → :class:`~quant.notify.Notification`."""
    return Notification(
        kind="calibration",
        title=f"{report.verdict.upper()} — {report.book_id}",
        body=f"{report.who_loses} → {report.next_action}",
        level=_VERDICT_LEVEL[report.verdict],
        data={
            "book_id": report.book_id,
            "verdict": report.verdict,
            "median_ratio": report.median_ratio,
            "mean_ratio": report.mean_ratio,
            "frac_outside_band": report.frac_outside_band,
            "n_periods": report.n_periods,
            "n_outside_band": report.n_outside_band,
            "band": list(report.band),
            "who_loses": report.who_loses,
            "blocked_by": list(report.blocked_by),
            "next_action": report.next_action,
            "family": report.family,
            **report.detail,
        },
    )


@runtime_checkable
class CalibrationSink(Protocol):
    def emit(self, report: CalibrationReport) -> None: ...


class NullCalibrationSink:
    def emit(self, report: CalibrationReport) -> None:
        return None


@dataclass
class NotifyCalibrationSink:
    """Reuse :class:`~quant.notify.NotificationManager` (same seam as decay)."""

    manager: NotificationManager

    def emit(self, report: CalibrationReport) -> None:
        self.manager.notify(calibration_notification(report))


def file_calibration_sink(
    path: Path | str = DEFAULT_CALIBRATION_ALERT_PATH,
) -> NotifyCalibrationSink:
    return NotifyCalibrationSink(NotificationManager([FileSink(Path(path))]))


@dataclass(frozen=True)
class BookCalibrationInput:
    """One book's panels for :meth:`CalibrationMonitor.evaluate` / daily patrol."""

    book_id: str
    returns: pd.DataFrame
    exposures: Mapping[str, pd.DataFrame]
    weights: pd.DataFrame
    family: str | None = None
    window: int = 21
    min_train: int = 252
    method: str = "ols"
    band: tuple[float, float] = DEFAULT_BAND
    fail_frac: float = DEFAULT_FAIL_FRAC
