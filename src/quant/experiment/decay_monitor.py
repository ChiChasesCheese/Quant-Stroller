"""DecayMonitor:把散落的 alpha-decay / live-vs-paper 证据收成一个深模块出口。

设计定稿见 ``docs/superpowers/specs/2026-07-18-decay-monitor-tracking-supervisor-design.md``。

现状(浅):衰减逻辑碎在四处——``capacity.sharpe_decay``(OOS 半窗 Sharpe)、
``reconcile``(live vs paper)、``incubation_gate``(决策后孵化),各自被
promote / patrol / web 分别调用,没有统一出口。本模块提供一个**窄接口**吃
「book + 收益流」,吐出可投影的 :class:`DecayReport`,让 promote / daily patrol /
web 健康条 / notify **共享同一判决**。

边界(**零新数学**,只组合现有函数):

- 不重写信号衰减物理(``research.grinold_decay``,qs-6yyk.13 迁出 src);本模块是 **book 健康**。
- 不把 capacity(F4) 变成杀闸(propshop:capacity 只报上界)。
- 不在 monitor 里拉 ``DataSource`` / 跑回测——调用方喂 Series。

verdict 聚合(``ok`` / ``warn`` / ``fail``,fail>warn>ok)是本模块唯一的**策略**
(非数学):任一硬失败条件(``oos_decay`` / ``live_decay`` / 孵化期满但 Sharpe 不达标)
→ ``fail``;仅「还在孵化(天数未满)」→ ``warn``;否则 ``ok``。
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
    """一本 book 的衰减健康快照——promote / patrol / UI / notify 共享的单一判决。"""

    book_id: str
    verdict: Verdict
    # 点估计(复用 capacity.sharpe_decay 字段)
    first_half_sharpe: float
    second_half_sharpe: float
    decay_ratio: float
    # 决策后孵化(可选;有 decision_ts 时填)
    incubation_days: int | None
    incubation_sharpe: float | None
    # live vs paper(可选;有 live_returns 时填)
    reconcile: ReconcileResult | None
    # 人类可读:谁亏 / 卡在哪 / 下一步
    who_loses: str
    blocked_by: tuple[str, ...]
    next_action: str
    # 原始数字,供 UI / TrackingSink
    detail: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class DecayMonitor(Protocol):
    """窄接口:吃 book + 收益流,吐 :class:`DecayReport`。"""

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
    ) -> DecayReport: ...


def _slice_from(returns: pd.Series, decision_ts: pd.Timestamp) -> pd.Series:
    """决策日起(含)的切片;index 非单调时先排序,空/无匹配返回空 Series。"""
    s = returns.dropna()
    if s.empty:
        return s
    s = s.sort_index()
    return s.loc[decision_ts:]


class DefaultDecayMonitor:
    """纯组合 ``sharpe_decay`` +(有 live)``reconcile`` +(有 decision_ts)``incubation_gate``。"""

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

        # 1) OOS 半窗 Sharpe(总是可算)
        decay = sharpe_decay(paper, periods_per_year=periods_per_year, min_ratio=min_ratio)
        first = float(decay["first_half_sharpe"])  # type: ignore[arg-type]
        second = float(decay["second_half_sharpe"])  # type: ignore[arg-type]
        ratio = float(decay["decay_ratio"])  # type: ignore[arg-type]

        # 2) live vs paper(仅当喂了 live)
        rec: ReconcileResult | None = None
        if live_returns is not None and not live_returns.dropna().empty:
            rec = reconcile(live_returns, paper, periods_per_year=periods_per_year)

        # 3) 决策后孵化(仅当喂了 decision_ts):优先 live,退回 paper,自决策日切片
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
    """把三路子信号合成 ok/warn/fail + 人类可读文案。本模块唯一的策略层。"""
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


# ---- alert sinks (复用 quant.notify 缝,不另起平行 API) ----------------------

_VERDICT_LEVEL: dict[Verdict, Level] = {
    "ok": Level.INFO,
    "warn": Level.WARN,
    "fail": Level.ERROR,
}


def decay_notification(report: DecayReport) -> Notification:
    """把 :class:`DecayReport` 映射成 :class:`~quant.notify.Notification`(与 routine_alerts 同形)。"""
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
    """衰减判决出口的缝:emit 一个 :class:`DecayReport`。"""

    def emit(self, report: DecayReport) -> None: ...


class NullDecaySink:
    """默认:什么都不做(判决权威仍是 ledger,ADR-0004)。"""

    def emit(self, report: DecayReport) -> None:
        return None


@dataclass
class NotifyDecaySink:
    """复用 :class:`~quant.notify.NotificationManager` 把 :class:`DecayReport` 发出去。

    ``FileDecaySink``(spec §2.3)= ``NotifyDecaySink(NotificationManager([FileSink(path)]))``
    ——不重复实现 JSONL 追加,直接复用 notify 缝,输出与 ``routine_alerts.jsonl`` 同形。
    """

    manager: NotificationManager

    def emit(self, report: DecayReport) -> None:
        self.manager.notify(decay_notification(report))


@dataclass
class FilteringDecaySink:
    """只转发 ``verdicts`` 内的判决——日巡超阈值走告警通道时用。"""

    inner: DecaySink
    verdicts: frozenset[Verdict] = frozenset({"warn", "fail"})

    def emit(self, report: DecayReport) -> None:
        if report.verdict in self.verdicts:
            self.inner.emit(report)


@dataclass
class FanoutDecaySink:
    """扇出到多个 :class:`DecaySink`;单 sink 失败不阻断其余(与 NotificationManager 同形)。"""

    sinks: tuple[DecaySink, ...]

    def emit(self, report: DecayReport) -> None:
        from loguru import logger

        for sink in self.sinks:
            try:
                sink.emit(report)
            except Exception as exc:  # one bad channel must not break the others
                logger.warning("decay sink {} failed: {}", type(sink).__name__, exc)


def file_decay_sink(path: Path | str = DEFAULT_DECAY_ALERT_PATH) -> NotifyDecaySink:
    """便捷构造:把判决追加进 ``decay_alerts.jsonl``(与 routine_alerts 同形)。"""
    return NotifyDecaySink(NotificationManager([FileSink(Path(path))]))


def alert_decay_sink(
    path: Path | str = DEFAULT_DECAY_ALERT_PATH,
    *,
    webhook_url: str | None = None,
    console: bool = True,
    webhook_transport: Callable[[str, dict[str, Any]], None] | None = None,
) -> DecaySink:
    """日巡出口:全部判决 → JSONL(desk 健康条);``warn``/``fail`` → console/webhook。

    不写 ledger(那是 ``qs-av1`` reconcile→ledger 本体);本缝只管告警通道。
    ``webhook_transport`` 可注入以便 hermetic 测试(默认走 :class:`~quant.notify.WebhookSink`
    内置 ``requests.post``)。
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
    """一本 book 的衰减评估输入——patrol / 调用方喂给 :meth:`DecayMonitor.evaluate`。"""

    book_id: str
    paper_returns: pd.Series
    live_returns: pd.Series | None = None
    decision_ts: pd.Timestamp | None = None
