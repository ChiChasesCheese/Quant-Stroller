"""DecayMonitor: gather the scattered alpha-decay / live-vs-paper evidence into one deep-module outlet.

The final design is in ``docs/superpowers/specs/2026-07-18-decay-monitor-tracking-supervisor-design.md``.

Current state (shallow): decay logic is scattered over four places -- ``capacity.sharpe_decay``
(OOS half-window Sharpe), ``reconcile`` (live vs paper), ``incubation_gate`` (post-decision
incubation), each called separately by promote / patrol / web, with no unified outlet. This
module provides a **narrow interface** that takes "book + return stream" and emits a projectable
:class:`DecayReport`, so promote / daily patrol / web health bar / notify **share one verdict**.

Boundary (**zero new math**, only composes existing functions):

- Does not rewrite ``alpha.decay`` (that is signal physics); this module is **book health**.
- Does not turn capacity (F4) into a kill gate (propshop: capacity only reports an upper bound).
- Does not fetch a ``DataSource`` / run backtests inside the monitor -- the caller feeds Series.

The verdict aggregation (``ok`` / ``warn`` / ``fail``, fail>warn>ok) is the only **policy** (not
math) in this module: any hard failure condition (``oos_decay`` / ``live_decay`` / incubation
period elapsed but Sharpe below the bar) -> ``fail``; only "still incubating (days not yet
reached)" -> ``warn``; otherwise ``ok``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

import pandas as pd

from quant.experiment.capacity import sharpe_decay
from quant.experiment.incubation import IncubationVerdict, incubation_gate
from quant.experiment.reconcile import ReconcileResult, reconcile
from quant.notify import (
    ConsoleSink,
    FileSink,
    Level,
    Notification,
    NotificationManager,
    NotificationSink,
    WebhookSink,
)

Verdict = Literal["ok", "warn", "fail"]

DEFAULT_DECAY_ALERT_PATH = Path("research/ops/decay_alerts.jsonl")


@dataclass(frozen=True)
class DecayReport:
    """Decay-health snapshot of one book -- the single verdict shared by promote / patrol / UI / notify."""

    book_id: str
    verdict: Verdict
    # point estimates (reuse the capacity.sharpe_decay fields)
    first_half_sharpe: float
    second_half_sharpe: float
    decay_ratio: float
    # post-decision incubation (optional; filled when decision_ts is given)
    incubation_days: int | None
    incubation_sharpe: float | None
    # live vs paper (optional; filled when live_returns is given)
    reconcile: ReconcileResult | None
    # human-readable: who is losing / where it is stuck / next step
    who_loses: str
    blocked_by: tuple[str, ...]
    next_action: str
    # raw numbers, for UI / sink
    detail: dict[str, Any] = field(default_factory=dict)


def _slice_from(returns: pd.Series, decision_ts: pd.Timestamp) -> pd.Series:
    """Slice from the decision date (inclusive); sorts first if the index is non-monotonic, returns an empty Series on empty/no match."""
    s = returns.dropna()
    if s.empty:
        return s
    s = s.sort_index()
    return s.loc[decision_ts:]


class DefaultDecayMonitor:
    """Pure composition of ``sharpe_decay`` + (with live) ``reconcile`` + (with decision_ts) ``incubation_gate``."""

    def evaluate(
        self,
        *,
        book_id: str,
        paper_returns: pd.Series,
        live_returns: pd.Series | None = None,
        decision_ts: pd.Timestamp | None = None,
        periods_per_year: int = 252,
        min_ratio: float = 0.5,
        min_overlap: int = 20,
        incubation_min_days: int = 90,
        incubation_min_sharpe: float = 0.0,
    ) -> DecayReport:
        paper = paper_returns.dropna()
        if paper.empty:
            return DecayReport(
                book_id=book_id,
                verdict="warn",
                first_half_sharpe=float("nan"),
                second_half_sharpe=float("nan"),
                decay_ratio=float("nan"),
                incubation_days=None,
                incubation_sharpe=None,
                reconcile=None,
                who_loses="empty paper track",
                blocked_by=(),
                next_action="no data — cannot evaluate",
                detail={"decay": None},
            )

        # 1) OOS half-window Sharpe (always computable)
        decay = sharpe_decay(paper, periods_per_year=periods_per_year, min_ratio=min_ratio)
        first = float(decay["first_half_sharpe"])  # type: ignore[arg-type]
        second = float(decay["second_half_sharpe"])  # type: ignore[arg-type]
        ratio = float(decay["decay_ratio"])  # type: ignore[arg-type]

        # 2) live vs paper (only when live was fed)
        rec: ReconcileResult | None = None
        if live_returns is not None and not live_returns.dropna().empty:
            rec = reconcile(live_returns, paper, periods_per_year=periods_per_year)

        # 3) post-decision incubation (only when decision_ts was fed): prefer live, fall back to paper, sliced from the decision date
        incub: IncubationVerdict | None = None
        if decision_ts is not None:
            stream = live_returns if live_returns is not None else paper
            sliced = _slice_from(stream, decision_ts)
            incub = incubation_gate(
                sliced,
                min_days=incubation_min_days,
                min_sharpe=incubation_min_sharpe,
                periods_per_year=periods_per_year,
            )

        verdict, who_loses, blocked_by, next_action = _aggregate(
            decay=decay,
            rec=rec,
            incub=incub,
            min_ratio=min_ratio,
            min_overlap=min_overlap,
        )

        detail: dict[str, Any] = {"decay": decay}
        if rec is not None:
            detail["reconcile"] = rec.summary()
        if incub is not None:
            detail["incubation"] = {
                "passed": incub.passed,
                "days_elapsed": incub.days_elapsed,
                "required_days": incub.required_days,
                "sharpe": incub.sharpe,
                "min_sharpe": incub.min_sharpe,
                "reason": incub.reason,
            }

        return DecayReport(
            book_id=book_id,
            verdict=verdict,
            first_half_sharpe=first,
            second_half_sharpe=second,
            decay_ratio=ratio,
            incubation_days=None if incub is None else incub.days_elapsed,
            incubation_sharpe=None if incub is None else incub.sharpe,
            reconcile=rec,
            who_loses=who_loses,
            blocked_by=blocked_by,
            next_action=next_action,
            detail=detail,
        )


def _aggregate(
    *,
    decay: dict[str, object],
    rec: ReconcileResult | None,
    incub: IncubationVerdict | None,
    min_ratio: float,
    min_overlap: int = 20,
) -> tuple[Verdict, str, tuple[str, ...], str]:
    """Combine the three sub-signals into ok/warn/fail + human-readable text. The only policy layer in this module."""
    blocked_by: list[str] = []
    reasons: list[str] = []

    if bool(decay["is_decaying"]):
        blocked_by.append("oos_decay")
        reasons.append(
            f"OOS Sharpe {float(decay['first_half_sharpe']):.2f}"  # type: ignore[arg-type]
            f"→{float(decay['second_half_sharpe']):.2f} (<{min_ratio:g}x)"  # type: ignore[arg-type]
        )

    thin_overlap = False
    if rec is not None and rec.n < min_overlap:
        # n=0 (or thin) must not silently read as OK — evidence is insufficient.
        thin_overlap = True
        reasons.append(f"insufficient live/paper overlap: {rec.n} (< {min_overlap})")
    elif (
        rec is not None and rec.paper_sharpe > 0 and rec.live_sharpe < min_ratio * rec.paper_sharpe
    ):
        blocked_by.append("live_decay")
        reasons.append(
            f"live Sharpe {rec.live_sharpe:.2f} < {min_ratio:g}x paper {rec.paper_sharpe:.2f}"
        )

    incubating = False
    if incub is not None and not incub.passed:
        if incub.days_elapsed < incub.required_days:
            incubating = True
            reasons.append(f"incubating {incub.days_elapsed}/{incub.required_days}d")
        else:
            blocked_by.append("incubation")
            reasons.append(f"incubation: {incub.reason}")

    if blocked_by:
        verdict: Verdict = "fail"
    elif incubating or thin_overlap:
        verdict = "warn"
    else:
        verdict = "ok"

    if "oos_decay" in blocked_by or "live_decay" in blocked_by:
        next_action = "archive REJECT — edge decayed"
    elif "incubation" in blocked_by:
        next_action = "archive REJECT — incubation failed"
    elif incubating:
        next_action = "keep incubating"
    elif thin_overlap:
        next_action = "widen live/paper overlap before trusting reconcile"
    else:
        next_action = "OK — continue track"

    who_loses = "; ".join(reasons) if reasons else "no material decay"
    return verdict, who_loses, tuple(blocked_by), next_action


# ---- alert sinks (reuse the quant.notify seam, no parallel API) ----------------------

_VERDICT_LEVEL: dict[Verdict, Level] = {
    "ok": Level.INFO,
    "warn": Level.WARN,
    "fail": Level.ERROR,
}


def decay_notification(report: DecayReport) -> Notification:
    """Map a :class:`DecayReport` to a :class:`~quant.notify.Notification` (same shape as routine_alerts)."""
    return Notification(
        kind="decay",
        title=f"{report.verdict.upper()} — {report.book_id}",
        body=f"{report.who_loses} → {report.next_action}",
        level=_VERDICT_LEVEL[report.verdict],
        data={
            **report.detail,
            "book_id": report.book_id,
            "verdict": report.verdict,
            "who_loses": report.who_loses,
            "decay_ratio": report.decay_ratio,
            "blocked_by": list(report.blocked_by),
            "next_action": report.next_action,
        },
    )


@runtime_checkable
class DecaySink(Protocol):
    """Seam for the decay-verdict outlet: emit one :class:`DecayReport`."""

    def emit(self, report: DecayReport) -> None: ...


class NullDecaySink:
    """Default: do nothing (verdict authority remains the ledger, ADR-0004)."""

    def emit(self, report: DecayReport) -> None:
        return None


@dataclass
class NotifyDecaySink:
    """Send a :class:`DecayReport` out by reusing :class:`~quant.notify.NotificationManager`.

    ``FileDecaySink``(spec §2.3)= ``NotifyDecaySink(NotificationManager([FileSink(path)]))``
    -- no duplicate JSONL-append implementation; reuse the notify seam directly, with output in the same shape as ``routine_alerts.jsonl``.
    """

    manager: NotificationManager

    def emit(self, report: DecayReport) -> None:
        self.manager.notify(decay_notification(report))


@dataclass
class FilteringDecaySink:
    """Forward only verdicts in ``verdicts`` -- for when the daily patrol routes over-threshold items to the alert channel."""

    inner: DecaySink
    verdicts: frozenset[Verdict] = frozenset({"warn", "fail"})

    def emit(self, report: DecayReport) -> None:
        if report.verdict in self.verdicts:
            self.inner.emit(report)


@dataclass
class FanoutDecaySink:
    """Fan out to several :class:`DecaySink`; one sink failing does not block the rest (same shape as NotificationManager)."""

    sinks: tuple[DecaySink, ...]

    def emit(self, report: DecayReport) -> None:
        from loguru import logger

        for sink in self.sinks:
            try:
                sink.emit(report)
            except Exception as exc:  # one bad channel must not break the others
                logger.warning("decay sink {} failed: {}", type(sink).__name__, exc)


def file_decay_sink(path: Path | str = DEFAULT_DECAY_ALERT_PATH) -> NotifyDecaySink:
    """Convenience constructor: append verdicts to ``decay_alerts.jsonl`` (same shape as routine_alerts)."""
    return NotifyDecaySink(NotificationManager([FileSink(Path(path))]))


def alert_decay_sink(
    path: Path | str = DEFAULT_DECAY_ALERT_PATH,
    *,
    webhook_url: str | None = None,
    console: bool = True,
    webhook_transport: Callable[[str, dict[str, Any]], None] | None = None,
) -> DecaySink:
    """Daily-patrol outlet: all verdicts -> JSONL (desk health bar); ``warn``/``fail`` -> console/webhook.

    Does not write the ledger (that is the ``qs-av1`` reconcile->ledger proper); this seam only
    handles the alert channel. ``webhook_transport`` can be injected for hermetic tests (the default
    uses the built-in ``requests.post`` of :class:`~quant.notify.WebhookSink`).
    """
    file_sink: DecaySink = file_decay_sink(path)
    alert_channels: list[NotificationSink] = []
    if console:
        # Console already filters below WARN; FilteringDecaySink is the semantic gate.
        alert_channels.append(ConsoleSink(min_level=Level.WARN))
    if webhook_url:
        kwargs: dict[str, Any] = {"url": webhook_url}
        if webhook_transport is not None:
            kwargs["transport"] = webhook_transport
        alert_channels.append(WebhookSink(**kwargs))
    if not alert_channels:
        return file_sink
    breach_sink: DecaySink = FilteringDecaySink(
        NotifyDecaySink(NotificationManager(alert_channels)),
        verdicts=frozenset({"warn", "fail"}),
    )
    return FanoutDecaySink((file_sink, breach_sink))


@dataclass(frozen=True)
class BookDecayInput:
    """Decay-evaluation input for one book -- fed by patrol / callers to :meth:`DefaultDecayMonitor.evaluate`."""

    book_id: str
    paper_returns: pd.Series
    live_returns: pd.Series | None = None
    decision_ts: pd.Timestamp | None = None
