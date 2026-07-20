"""Notifications — fan-out alerting, freqtrade's ``rpc`` / webhook subsystem analog.

freqtrade's ``RPCManager`` fans one event out to many channels (Telegram, REST,
webhook) and one dead channel never breaks the others. We do the same, minus the
remote *control* surface (we are research-first, so this is outbound-only): a
``NotificationManager`` pushes a ``Notification`` to every ``NotificationSink``,
isolating per-sink failures.

Sinks ship for console, append-only JSONL file, and HTTP webhook. The webhook
transport is injected (defaults to ``requests.post``) so the whole module is
testable with zero network. Wire it into ``run_experiment`` (verdict), the daily
flow (orders placed), or ``audit_bars`` (data-quality FAIL) to get told when
something worth knowing happens.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from loguru import logger


class Level(StrEnum):
    INFO = "info"
    WARN = "warn"
    ERROR = "error"


_RANK: dict[Level, int] = {Level.INFO: 0, Level.WARN: 1, Level.ERROR: 2}


@dataclass(frozen=True)
class Notification:
    kind: str
    title: str
    body: str = ""
    level: Level = Level.INFO
    data: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "title": self.title,
            "body": self.body,
            "level": self.level.value,
            "data": self.data,
        }


@runtime_checkable
class NotificationSink(Protocol):
    def send(self, event: Notification) -> None: ...


@dataclass
class ConsoleSink:
    """Write events through a ``writer`` (defaults to loguru). Filters below ``min_level``."""

    writer: Callable[[str], None] | None = None
    min_level: Level = Level.INFO

    def send(self, event: Notification) -> None:
        if _RANK[event.level] < _RANK[self.min_level]:
            return
        line = f"[{event.level.value.upper()}] {event.kind}: {event.title}"
        if event.body:
            line += f" — {event.body}"
        if self.writer is not None:
            self.writer(line)
        else:
            logger.log(event.level.name if event.level is not Level.WARN else "WARNING", line)


@dataclass
class FileSink:
    """Append each event as one JSON line — a durable, greppable audit trail."""

    path: Path

    def send(self, event: Notification) -> None:
        from datetime import UTC, datetime

        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = event.as_dict()
        # Desk 24h health bar filters on ``ts``; keep Notification itself timestamp-free
        # so in-memory / webhook payloads stay minimal. File audit trail stamps on write.
        payload.setdefault("ts", datetime.now(UTC).isoformat())
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, default=str) + "\n")


def _default_transport(url: str, payload: dict[str, Any]) -> None:
    import requests

    requests.post(url, json=payload, timeout=10)


@dataclass
class WebhookSink:
    """POST the event payload to a URL. ``transport`` is injectable for testing."""

    url: str
    transport: Callable[[str, dict[str, Any]], None] = _default_transport

    def send(self, event: Notification) -> None:
        self.transport(self.url, event.as_dict())


class NotificationManager:
    """Fan one event out to every sink; a failing sink never breaks the rest."""

    def __init__(self, sinks: list[NotificationSink]) -> None:
        self._sinks = sinks

    def notify(self, event: Notification) -> int:
        """Send to all sinks; return how many succeeded."""
        ok = 0
        for sink in self._sinks:
            try:
                sink.send(event)
                ok += 1
            except Exception as exc:  # one bad channel must not break the others
                logger.warning("notification sink {} failed: {}", type(sink).__name__, exc)
        return ok


# ---- convenience builders --------------------------------------------------


def experiment_verdict(*, exp_id: str, family: str, verdict: str, sharpe: float) -> Notification:
    passed = verdict.upper() == "PASS"
    return Notification(
        kind="experiment",
        title=f"{verdict} — {family}",
        body=f"OOS Sharpe {sharpe:.2f}",
        level=Level.INFO if passed else Level.WARN,
        data={"exp_id": exp_id, "family": family, "verdict": verdict, "sharpe": sharpe},
    )


def data_quality_alert(*, symbol: str, status: str, detail: str) -> Notification:
    level = Level.ERROR if status.lower() == "fail" else Level.WARN
    return Notification(
        kind="data_quality",
        title=f"data quality {status.upper()} — {symbol}",
        body=detail,
        level=level,
        data={"symbol": symbol, "status": status},
    )


DEFAULT_EXPERIMENT_ALERT_PATH = Path("research/ops/experiment_alerts.jsonl")


def promotion_verdict(
    *,
    name: str,
    confirmed: bool,
    research_sharpe: float,
    execution_sharpe: float | None = None,
    family: str = "promotion",
) -> Notification:
    """Map a dual-gate promotion outcome to a :class:`Notification`."""
    status = "CONFIRMED" if confirmed else "REJECTED"
    parts = [f"research Sharpe {research_sharpe:.2f}"]
    if execution_sharpe is not None:
        parts.append(f"execution Sharpe {execution_sharpe:.2f}")
    return Notification(
        kind="promotion",
        title=f"{status} — {name}",
        body="; ".join(parts),
        level=Level.INFO if confirmed else Level.WARN,
        data={
            "name": name,
            "family": family,
            "confirmed": confirmed,
            "research_sharpe": research_sharpe,
            "execution_sharpe": execution_sharpe,
        },
    )


def build_notify_manager(
    *,
    console: bool = False,
    path: Path | str | None = None,
    webhook_url: str | None = None,
) -> NotificationManager | None:
    """Optional notify outlet for experiment/promote.

    Default (no args) returns ``None`` — CI stays quiet. Pass ``console=True`` and/or
    ``path=`` (FileSink JSONL) and/or ``webhook_url=`` to enable channels.
    """
    sinks: list[NotificationSink] = []
    if console:
        sinks.append(ConsoleSink(min_level=Level.INFO))
    if path is not None:
        sinks.append(FileSink(Path(path)))
    if webhook_url:
        sinks.append(WebhookSink(url=webhook_url))
    if not sinks:
        return None
    return NotificationManager(sinks)


def emit_notify(manager: NotificationManager | None, event: Notification) -> int:
    """Fire one event when a manager is wired; no-op when ``None`` (default / CI quiet)."""
    if manager is None:
        return 0
    return manager.notify(event)
