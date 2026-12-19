"""DecayMonitor unit tests: verdict aggregation boundaries + graceful degradation + FileDecaySink
shape.

Fully hermetic: pure synthetic return Series, no network, no file dependency (FileSink: tmp_path).
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from quant.experiment.decay_monitor import (
    BookDecayInput,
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
    """Positive Sharpe, both halves distributed alike (n and n//2 both multiples of 4) -> not
    decaying."""
    pat = [0.010, 0.002, 0.015, 0.004]
    return _series([pat[i % 4] for i in range(n)])


def _decaying(n: int = 200) -> pd.Series:
    """First half positive, second half negative -> is_decaying."""
    up = [0.020, 0.005, 0.018, 0.007]
    dn = [-0.015, -0.004, -0.020, -0.006]
    h = n // 2
    return _series([up[i % 4] for i in range(h)] + [dn[i % 4] for i in range(n - h)])


def _poor(n: int = 200) -> pd.Series:
    """Negative Sharpe (used as the live leg, triggers live_decay)."""
    pat = [-0.008, 0.001, -0.006, 0.0]
    return _series([pat[i % 4] for i in range(n)])


def _negative(n: int = 120) -> pd.Series:
    """Negative drift but first-half Sharpe not positive (avoids triggering oos_decay, isolating the
    incubation hard failure)."""
    pat = [-0.003, 0.001, -0.004, 0.0]
    return _series([pat[i % 4] for i in range(n)])


def test_healthy_book_ok() -> None:
    rep = DefaultDecayMonitor().evaluate(book_id="b1", paper_returns=_healthy())
    assert rep.verdict == "ok"
    assert rep.blocked_by == ()
    assert rep.next_action == "OK — continue track"
    assert rep.who_loses == "no material decay"
    assert rep.first_half_sharpe > 0
    # no live / no decision_ts -> optional fields degrade to None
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
    """paper healthy, live poor -> only live_decay triggers, oos does not."""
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
    """Days since decision below min_days -> warn / keep incubating (not fail)."""
    paper = _healthy(32)  # 31-day span < 90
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
    """Enough days but realized Sharpe below the bar -> fail / archive."""
    paper = _negative(120)  # 119-day span >= 90, Sharpe < 0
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
    """Feed live + decision_ts together: reconcile and incubation fields are both filled, detail is
    complete."""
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
    # same shape as routine_alerts.jsonl: kind/title/body/level/data
    assert row["kind"] == "decay"
    assert row["data"]["book_id"] == "bk"
    assert row["data"]["verdict"] in {"ok", "warn", "fail"}
    assert row["level"] == "error"  # fail → ERROR

    # append semantics: emit once more -> two lines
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
    # can be expanded straight into evaluate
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
