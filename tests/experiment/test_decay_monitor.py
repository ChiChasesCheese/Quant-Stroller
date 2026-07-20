"""DecayMonitor 单测:verdict 聚合边界 + 优雅降级 + FileDecaySink 同形。

全 hermetic:纯合成收益 Series,零网络、零文件依赖(FileSink 用 tmp_path)。
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from quant.experiment.decay_monitor import (
    BookDecayInput,
    DecayMonitor,
    DecayReport,
    DecaySink,
    DefaultDecayMonitor,
    FilteringDecaySink,
    NotifyDecaySink,
    NullDecaySink,
    alert_decay_sink,
    decay_notification,
    file_decay_sink,
)
from quant.notify import Level, Notification, NotificationManager


def _series(values: list[float], start: str = "2024-01-01") -> pd.Series:
    idx = pd.date_range(start, periods=len(values), freq="D")
    return pd.Series(values, index=idx)


def _healthy(n: int = 200) -> pd.Series:
    """正 Sharpe、两半分布一致(n、n//2 均为 4 的倍数)→ 不衰减。"""
    pat = [0.010, 0.002, 0.015, 0.004]
    return _series([pat[i % 4] for i in range(n)])


def _decaying(n: int = 200) -> pd.Series:
    """前半正、后半负 → is_decaying。"""
    up = [0.020, 0.005, 0.018, 0.007]
    dn = [-0.015, -0.004, -0.020, -0.006]
    h = n // 2
    return _series([up[i % 4] for i in range(h)] + [dn[i % 4] for i in range(n - h)])


def _poor(n: int = 200) -> pd.Series:
    """负 Sharpe(用作 live 腿,触发 live_decay)。"""
    pat = [-0.008, 0.001, -0.006, 0.0]
    return _series([pat[i % 4] for i in range(n)])


def _negative(n: int = 120) -> pd.Series:
    """负漂移但前半 Sharpe 不为正(避免 oos_decay 触发,隔离 incubation 硬失败)。"""
    pat = [-0.003, 0.001, -0.004, 0.0]
    return _series([pat[i % 4] for i in range(n)])


def test_healthy_book_ok() -> None:
    rep = DefaultDecayMonitor().evaluate(book_id="b1", paper_returns=_healthy())
    assert rep.verdict == "ok"
    assert rep.blocked_by == ()
    assert rep.next_action == "OK — continue track"
    assert rep.who_loses == "no material decay"
    assert rep.first_half_sharpe > 0
    # 无 live / 无 decision_ts → 可选字段降级为 None
    assert rep.reconcile is None
    assert rep.incubation_days is None
    assert rep.incubation_sharpe is None
    assert rep.detail["decay"] is not None
    assert "reconcile" not in rep.detail
    assert "incubation" not in rep.detail


def test_oos_decay_fails() -> None:
    rep = DefaultDecayMonitor().evaluate(book_id="b2", paper_returns=_decaying())
    assert rep.verdict == "fail"
    assert rep.blocked_by == ("oos_decay",)
    assert rep.next_action == "archive REJECT — edge decayed"
    assert rep.first_half_sharpe > rep.second_half_sharpe


def test_live_decay_fails_isolated() -> None:
    """paper 健康、live 差 → 仅 live_decay 触发,oos 不触发。"""
    rep = DefaultDecayMonitor().evaluate(
        book_id="b3", paper_returns=_healthy(), live_returns=_poor()
    )
    assert rep.verdict == "fail"
    assert "live_decay" in rep.blocked_by
    assert "oos_decay" not in rep.blocked_by
    assert rep.reconcile is not None
    assert rep.reconcile.live_sharpe < rep.reconcile.paper_sharpe
    assert "reconcile" in rep.detail


def test_still_incubating_warns() -> None:
    """决策后天数未满 min_days → warn / keep incubating(非 fail)。"""
    paper = _healthy(32)  # 31 天跨度 < 90
    rep = DefaultDecayMonitor().evaluate(
        book_id="b4",
        paper_returns=paper,
        decision_ts=paper.index[0],
        incubation_min_days=90,
    )
    assert rep.verdict == "warn"
    assert rep.next_action == "keep incubating"
    assert rep.blocked_by == ()
    assert rep.incubation_days == 31


def test_incubation_hard_fail() -> None:
    """天数已满但实现 Sharpe 不达标 → fail / archive。"""
    paper = _negative(120)  # 119 天跨度 >= 90,Sharpe < 0
    rep = DefaultDecayMonitor().evaluate(
        book_id="b5",
        paper_returns=paper,
        decision_ts=paper.index[0],
        incubation_min_days=90,
        incubation_min_sharpe=0.0,
    )
    assert rep.verdict == "fail"
    assert "incubation" in rep.blocked_by
    assert "oos_decay" not in rep.blocked_by
    assert rep.next_action == "archive REJECT — incubation failed"


def test_empty_paper_degrades_to_warn() -> None:
    rep = DefaultDecayMonitor().evaluate(book_id="b6", paper_returns=pd.Series(dtype=float))
    assert rep.verdict == "warn"
    assert rep.who_loses == "empty paper track"
    assert rep.next_action == "no data — cannot evaluate"
    assert rep.blocked_by == ()
    assert rep.detail["decay"] is None


def test_thin_live_paper_overlap_warns() -> None:
    """Disjoint (or too-thin) live/paper calendars must not silently OK reconcile."""
    paper = _healthy(200)
    # live sits entirely after paper → inner-join overlap = 0
    live = _series([0.01] * 30, start="2025-01-01")
    rep = DefaultDecayMonitor().evaluate(
        book_id="b6b", paper_returns=paper, live_returns=live, min_overlap=20
    )
    assert rep.verdict == "warn"
    assert "insufficient live/paper overlap" in rep.who_loses
    assert rep.next_action == "widen live/paper overlap before trusting reconcile"
    assert rep.blocked_by == ()
    assert rep.reconcile is not None
    assert rep.reconcile.n == 0


def test_all_three_signals_combine() -> None:
    """live + decision_ts 同时喂:reconcile 与 incubation 字段都填,detail 完整。"""
    paper = _healthy(120)
    live = _healthy(120)
    rep = DefaultDecayMonitor().evaluate(
        book_id="b7",
        paper_returns=paper,
        live_returns=live,
        decision_ts=paper.index[0],
        incubation_min_days=90,
    )
    assert rep.reconcile is not None
    assert rep.incubation_days == 119
    assert rep.incubation_sharpe is not None
    assert "reconcile" in rep.detail
    assert "incubation" in rep.detail


def test_default_monitor_satisfies_protocol() -> None:
    assert isinstance(DefaultDecayMonitor(), DecayMonitor)


# ---- sinks ----------------------------------------------------------------


def test_null_sink_is_noop() -> None:
    sink = NullDecaySink()
    assert isinstance(sink, DecaySink)
    rep = DefaultDecayMonitor().evaluate(book_id="b", paper_returns=_healthy())
    assert sink.emit(rep) is None


def test_file_decay_sink_writes_one_jsonl_line(tmp_path: Path) -> None:
    path = tmp_path / "decay_alerts.jsonl"
    sink = file_decay_sink(path)
    assert isinstance(sink, (NotifyDecaySink, DecaySink))
    rep = DefaultDecayMonitor().evaluate(book_id="bk", paper_returns=_decaying())
    sink.emit(rep)

    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    # 与 routine_alerts.jsonl 同形:kind/title/body/level/data
    assert row["kind"] == "decay"
    assert row["data"]["book_id"] == "bk"
    assert row["data"]["verdict"] in {"ok", "warn", "fail"}
    assert row["level"] == "error"  # fail → ERROR

    # 追加语义:再 emit 一次 → 两行
    sink.emit(rep)
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2


def test_decay_notification_level_mapping() -> None:
    ok = DefaultDecayMonitor().evaluate(book_id="b", paper_returns=_healthy())
    fail = DefaultDecayMonitor().evaluate(book_id="b", paper_returns=_decaying())
    assert decay_notification(ok).level is Level.INFO
    assert decay_notification(fail).level is Level.ERROR
    warn = DefaultDecayMonitor().evaluate(
        book_id="b",
        paper_returns=_healthy(32),
        decision_ts=_healthy(32).index[0],
        incubation_min_days=90,
    )
    assert decay_notification(warn).level is Level.WARN


def test_book_decay_input_defaults() -> None:
    inp = BookDecayInput(book_id="b", paper_returns=_healthy())
    assert inp.live_returns is None
    assert inp.decision_ts is None
    # 可直接展开进 evaluate
    rep: DecayReport = DefaultDecayMonitor().evaluate(
        book_id=inp.book_id,
        paper_returns=inp.paper_returns,
        live_returns=inp.live_returns,
        decision_ts=inp.decision_ts,
    )
    assert rep.book_id == "b"


# ---- qs-1yp.2: threshold breach → notify channel ---------------------------


class _CaptureSink:
    """Test double: collect Notification payloads without I/O."""

    def __init__(self) -> None:
        self.events: list[Notification] = []

    def send(self, event: Notification) -> None:
        self.events.append(event)


def test_filtering_decay_sink_forwards_only_breaches() -> None:
    captured = _CaptureSink()
    sink = FilteringDecaySink(
        NotifyDecaySink(NotificationManager([captured])),
        verdicts=frozenset({"warn", "fail"}),
    )
    ok = DefaultDecayMonitor().evaluate(book_id="ok", paper_returns=_healthy())
    fail = DefaultDecayMonitor().evaluate(book_id="fail", paper_returns=_decaying())
    sink.emit(ok)
    sink.emit(fail)
    assert [e.data["book_id"] for e in captured.events] == ["fail"]
    assert captured.events[0].level is Level.ERROR


def test_alert_decay_sink_files_all_and_webhooks_breaches_only(tmp_path: Path) -> None:
    path = tmp_path / "decay_alerts.jsonl"
    posted: list[dict] = []

    def transport(url: str, payload: dict) -> None:
        assert url == "https://hooks.example/decay"
        posted.append(payload)

    sink = alert_decay_sink(
        path,
        webhook_url="https://hooks.example/decay",
        console=False,
        webhook_transport=transport,
    )
    assert isinstance(sink, DecaySink)
    ok = DefaultDecayMonitor().evaluate(book_id="healthy", paper_returns=_healthy())
    fail = DefaultDecayMonitor().evaluate(book_id="rotten", paper_returns=_decaying())
    sink.emit(ok)
    sink.emit(fail)

    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert {r["data"]["book_id"] for r in rows} == {"healthy", "rotten"}
    # Desk health sees every verdict; the alert channel only fires on breach.
    assert len(posted) == 1
    assert posted[0]["kind"] == "decay"
    assert posted[0]["data"]["book_id"] == "rotten"
    assert posted[0]["level"] == "error"
