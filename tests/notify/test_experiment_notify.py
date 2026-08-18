"""qs-1yp.23: optional experiment/promote → notify wiring (default off = CI quiet)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.harness import run_experiment
from quant.experiment.promotion import Candidate, promote
from quant.notify import (
    ConsoleSink,
    FileSink,
    Level,
    Notification,
    NotificationManager,
    build_notify_manager,
    experiment_verdict,
    promotion_verdict,
)
from quant.strategy.base import Signal, Strategy


class _Recorder:
    def __init__(self) -> None:
        self.events: list[Notification] = []

    def send(self, event: Notification) -> None:
        self.events.append(event)


# ---- mapping ---------------------------------------------------------------


def test_experiment_verdict_maps_pass_and_reject() -> None:
    passed = experiment_verdict(exp_id="e1", family="mom", verdict="PASS", sharpe=1.2)
    assert passed.kind == "experiment"
    assert passed.level is Level.INFO
    assert passed.data["verdict"] == "PASS"

    rejected = experiment_verdict(exp_id="e2", family="mom", verdict="REJECT", sharpe=-0.1)
    assert rejected.level is Level.WARN
    assert rejected.data["verdict"] == "REJECT"


def test_promotion_verdict_maps_confirmed_and_rejected() -> None:
    ok = promotion_verdict(
        name="good",
        confirmed=True,
        research_sharpe=1.1,
        execution_sharpe=0.9,
        family="promotion",
    )
    assert ok.kind == "promotion"
    assert ok.level is Level.INFO
    assert "CONFIRMED" in ok.title
    assert ok.data["confirmed"] is True
    assert ok.data["execution_sharpe"] == 0.9

    bad = promotion_verdict(
        name="bad",
        confirmed=False,
        research_sharpe=0.2,
        execution_sharpe=None,
        family="promotion",
    )
    assert bad.level is Level.WARN
    assert "REJECTED" in bad.title
    assert bad.data["confirmed"] is False
    assert bad.data["execution_sharpe"] is None


# ---- factory (default off = CI quiet) --------------------------------------


def test_build_notify_manager_default_off() -> None:
    assert build_notify_manager() is None


def test_build_notify_manager_console_only() -> None:
    mgr = build_notify_manager(console=True)
    assert mgr is not None
    assert len(mgr._sinks) == 1
    assert isinstance(mgr._sinks[0], ConsoleSink)


def test_build_notify_manager_file_jsonl(tmp_path: Path) -> None:
    path = tmp_path / "experiment_alerts.jsonl"
    mgr = build_notify_manager(path=path)
    assert mgr is not None
    assert isinstance(mgr._sinks[0], FileSink)
    mgr.notify(experiment_verdict(exp_id="e", family="f", verdict="PASS", sharpe=1.0))
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["kind"] == "experiment"
    assert "ts" in rows[0]


# ---- run_experiment wiring -------------------------------------------------


def _panel(n: int = 400, cols: int = 4, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2019-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def _leaky(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = bundle["close"]
    return (c.shift(-1) > c).astype(float)


def test_run_experiment_default_notify_is_quiet(tmp_path: Path) -> None:
    """CI quiet: no notify arg → no fan-out (even if ConsoleSink would be noisy)."""
    res = run_experiment(
        _leaky,
        {"close": _panel()},
        family="notify_quiet",
        lookback=20,
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
    )
    assert res.verdict == "REJECT"  # truncation gate — deterministic


def test_run_experiment_notifies_when_manager_injected(tmp_path: Path) -> None:
    rec = _Recorder()
    mgr = NotificationManager([rec])
    res = run_experiment(
        _leaky,
        {"close": _panel()},
        family="notify_wire",
        lookback=20,
        holding=5,
        n_trials=1,
        ledger_root=tmp_path,
        notify=mgr,
    )
    assert len(rec.events) == 1
    ev = rec.events[0]
    assert ev.kind == "experiment"
    assert ev.data["exp_id"] == res.exp_id
    assert ev.data["verdict"] == res.verdict
    assert ev.data["sharpe"] == res.sharpe


# ---- promote wiring (research-reject path — no nautilus) -------------------


class _BuyHold(Strategy):
    name = "buyhold"

    def signals(self, bars: pd.DataFrame) -> Signal:
        entries = pd.Series(False, index=bars.index)
        entries.iloc[1] = True
        return Signal(long_entries=entries, long_exits=pd.Series(False, index=bars.index))


def _candidate(name: str, signal_fn) -> Candidate:  # type: ignore[no-untyped-def]
    idx = pd.date_range("2021-01-01", periods=120, freq="D", tz="UTC")
    px = np.linspace(100.0, 150.0, 120)
    bars = pd.DataFrame(
        {"ts": idx, "open": px, "high": px * 1.001, "low": px * 0.999, "close": px, "volume": 1e6}
    )
    close = bars.set_index("ts")[["close"]].rename(columns={"close": "X"})
    return Candidate(
        name=name,
        signal_fn=signal_fn,
        strategy=_BuyHold(),
        bundle={"close": close},
        bars=bars,
        symbol="us.stock.X",
    )


def test_promote_notifies_experiment_and_promotion_on_research_reject(tmp_path: Path) -> None:
    rec = _Recorder()
    mgr = NotificationManager([rec])
    results = promote(
        [_candidate("leaky", _leaky)],
        ledger_root=tmp_path,
        n_trials=1,
        notify=mgr,
    )
    assert len(results) == 1
    assert results[0].confirmed is False
    kinds = [e.kind for e in rec.events]
    assert kinds == ["experiment", "promotion"]
    assert rec.events[0].data["verdict"] == "REJECT"
    assert rec.events[1].data["confirmed"] is False
    assert rec.events[1].data["name"] == "leaky"
