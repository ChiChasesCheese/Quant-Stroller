"""DeskProjection — read-only JSONL/ledger → desk views (hermetic)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from quant.experiment.desk_projection import FileDeskProjection


def test_health_missing_files_is_empty(tmp_path: Path) -> None:
    proj = FileDeskProjection(
        decay_alert_path=tmp_path / "missing_decay.jsonl",
        routine_alert_path=tmp_path / "missing_routine.jsonl",
    )
    snap = proj.health(hours=24)
    assert snap.total == 0
    assert snap.hours == 24
    assert snap.by_level["info"] == 0
    assert snap.decay_path.endswith("missing_decay.jsonl")
    assert snap.routine_path.endswith("missing_routine.jsonl")


def test_health_aggregates_recent_alerts(tmp_path: Path) -> None:
    decay = tmp_path / "decay_alerts.jsonl"
    routine = tmp_path / "routine_alerts.jsonl"
    decay.write_text(
        json.dumps(
            {
                "kind": "decay",
                "title": "FAIL — b1",
                "level": "error",
                "ts": "2099-01-01T00:00:00+00:00",
                "data": {"book_id": "b1", "verdict": "fail"},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    routine.write_text(
        json.dumps(
            {
                "kind": "routine",
                "title": "ok",
                "level": "info",
                "ts": "2099-01-01T01:00:00+00:00",
                "data": {},
            }
        )
        + "\n"
        + json.dumps(
            {
                "kind": "routine",
                "title": "old",
                "level": "warn",
                "ts": "2000-01-01T00:00:00+00:00",
                "data": {},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    proj = FileDeskProjection(decay_alert_path=decay, routine_alert_path=routine)
    snap = proj.health(hours=24)
    assert snap.total == 2
    assert snap.by_kind["decay"] == 1
    assert snap.by_kind["routine"] == 1
    assert snap.by_level["error"] == 1
    assert snap.by_level["info"] == 1


def test_decay_returns_latest_for_book(tmp_path: Path) -> None:
    path = tmp_path / "decay_alerts.jsonl"
    lines = [
        {
            "kind": "decay",
            "level": "info",
            "data": {
                "book_id": "bk",
                "verdict": "ok",
                "who_loses": "no material decay",
                "next_action": "OK — continue track",
                "blocked_by": [],
            },
        },
        {
            "kind": "decay",
            "level": "error",
            "data": {
                "book_id": "bk",
                "verdict": "fail",
                "who_loses": "OOS Sharpe eroded",
                "next_action": "archive REJECT — edge decayed",
                "blocked_by": ["oos_decay"],
                "decay_ratio": 0.2,
            },
        },
    ]
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    proj = FileDeskProjection(decay_alert_path=path)
    ev = proj.decay("bk")
    assert ev.verdict == "fail"
    assert ev.who_loses == "OOS Sharpe eroded"
    assert ev.next_action.startswith("archive REJECT")
    assert ev.blocked_by == ("oos_decay",)
    assert ev.decay_ratio == pytest.approx(0.2)
    assert ev.source == "decay_alerts"


def test_decay_missing_book_degrades(tmp_path: Path) -> None:
    proj = FileDeskProjection(decay_alert_path=tmp_path / "none.jsonl")
    ev = proj.decay("ghost")
    assert ev.verdict == "warn"
    assert ev.source == "empty"
    assert ev.book_id == "ghost"


def test_report_card_empty_ledger(tmp_path: Path) -> None:
    proj = FileDeskProjection(ledger_root=tmp_path / "no-ledger")
    card = proj.report_card("x")
    assert card.family == "x"
    assert card.n_trials == 0
    assert "no ledger" in card.mechanism or "empty" in card.who_loses
