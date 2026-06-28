from __future__ import annotations

import json

from quant.notify import (
    ConsoleSink,
    FileSink,
    Level,
    Notification,
    NotificationManager,
    WebhookSink,
    data_quality_alert,
    experiment_verdict,
)


class _Recorder:
    """A fake sink that records what it received."""

    def __init__(self) -> None:
        self.events: list[Notification] = []

    def send(self, event: Notification) -> None:
        self.events.append(event)


class _Boom:
    def send(self, event: Notification) -> None:
        raise RuntimeError("sink down")


# ---- Notification ----------------------------------------------------------


def test_notification_defaults() -> None:
    n = Notification(kind="test", title="hi")
    assert n.body == ""
    assert n.level is Level.INFO
    assert n.data == {}


# ---- ConsoleSink -----------------------------------------------------------


def test_console_sink_writes_through_writer() -> None:
    lines: list[str] = []
    sink = ConsoleSink(writer=lines.append)
    sink.send(Notification(kind="exp", title="PASS", body="sharpe 1.2"))
    assert len(lines) == 1
    assert "PASS" in lines[0]


def test_console_sink_respects_min_level() -> None:
    lines: list[str] = []
    sink = ConsoleSink(writer=lines.append, min_level=Level.WARN)
    sink.send(Notification(kind="x", title="info", level=Level.INFO))  # filtered
    sink.send(Notification(kind="x", title="warn", level=Level.WARN))  # passes
    sink.send(Notification(kind="x", title="err", level=Level.ERROR))  # passes
    assert len(lines) == 2
    assert "warn" in lines[0] and "err" in lines[1]


# ---- FileSink --------------------------------------------------------------


def test_file_sink_appends_jsonl(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "events.jsonl"
    sink = FileSink(path=path)
    sink.send(Notification(kind="exp", title="A", data={"sharpe": 1.0}))
    sink.send(Notification(kind="exp", title="B", level=Level.WARN))
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert len(rows) == 2
    assert rows[0]["title"] == "A" and rows[0]["data"]["sharpe"] == 1.0
    assert rows[1]["level"] == "warn"


# ---- WebhookSink (no network: injected transport) --------------------------


def test_webhook_sink_posts_payload_via_transport() -> None:
    sent: list[tuple[str, dict]] = []
    sink = WebhookSink(url="https://hook.example/x", transport=lambda u, p: sent.append((u, p)))
    sink.send(Notification(kind="alert", title="dq", body="FAIL", level=Level.ERROR))
    assert len(sent) == 1
    url, payload = sent[0]
    assert url == "https://hook.example/x"
    assert payload["kind"] == "alert"
    assert payload["title"] == "dq"
    assert payload["level"] == "error"


# ---- NotificationManager ---------------------------------------------------


def test_manager_fans_out_to_all_sinks() -> None:
    a, b = _Recorder(), _Recorder()
    mgr = NotificationManager([a, b])
    ok = mgr.notify(Notification(kind="x", title="hello"))
    assert ok == 2
    assert a.events[0].title == "hello"
    assert b.events[0].title == "hello"


def test_manager_isolates_a_failing_sink() -> None:
    good = _Recorder()
    mgr = NotificationManager([_Boom(), good])
    ok = mgr.notify(Notification(kind="x", title="resilient"))
    assert ok == 1  # one succeeded despite the other raising
    assert good.events[0].title == "resilient"


def test_manager_empty_is_safe() -> None:
    assert NotificationManager([]).notify(Notification(kind="x", title="t")) == 0


# ---- helpers ---------------------------------------------------------------


def test_experiment_verdict_helper() -> None:
    n = experiment_verdict(exp_id="e1", family="momentum", verdict="REJECT", sharpe=0.21)
    assert n.kind == "experiment"
    assert "REJECT" in n.title
    assert n.level is Level.WARN  # REJECT -> WARN
    assert n.data["exp_id"] == "e1" and n.data["sharpe"] == 0.21

    passed = experiment_verdict(exp_id="e2", family="value", verdict="PASS", sharpe=1.4)
    assert passed.level is Level.INFO  # PASS -> INFO


def test_data_quality_alert_helper() -> None:
    n = data_quality_alert(symbol="us.stock.AAPL", status="fail", detail="ohlc violations")
    assert n.kind == "data_quality"
    assert n.level is Level.ERROR  # fail -> ERROR
    warn = data_quality_alert(symbol="x", status="warn", detail="staleness")
    assert warn.level is Level.WARN
