"""Desk API — thin routes over FileDeskProjection (hermetic)."""

from __future__ import annotations

import inspect
import json
from pathlib import Path

from fastapi.testclient import TestClient

from quant.experiment.desk_projection import FileDeskProjection
from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def _swap_projection(proj: FileDeskProjection):
    import quant.web.routers.desk as desk

    orig = desk._projection
    desk._projection = proj
    return desk, orig


def test_desk_router_hides_path_and_jsonl_details() -> None:
    """DoD: desk routes must not scatter DEFAULT_DECAY_ALERT_PATH / JSONL I/O."""
    import quant.web.routers.desk as desk

    src = inspect.getsource(desk)
    assert "DEFAULT_DECAY_ALERT_PATH" not in src
    assert "DEFAULT_CALIBRATION_ALERT_PATH" not in src
    assert "json.loads" not in src
    assert "_read_jsonl" not in src
    assert "load_ledger" not in src
    assert "FileDeskProjection" in src


def test_desk_health_missing_files_is_empty_200(tmp_path: Path) -> None:
    proj = FileDeskProjection(
        decay_alert_path=tmp_path / "missing_decay.jsonl",
        calibration_alert_path=tmp_path / "missing_calib.jsonl",
        routine_alert_path=tmp_path / "missing_routine.jsonl",
    )
    desk, orig = _swap_projection(proj)
    try:
        resp = _client().get("/api/reports/desk/health")
    finally:
        desk._projection = orig
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 0
    assert body["hours"] == 24
    assert body["by_level"]["info"] == 0


def test_desk_health_aggregates_recent_alerts(tmp_path: Path) -> None:
    decay = tmp_path / "decay_alerts.jsonl"
    calib = tmp_path / "calibration_alerts.jsonl"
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
    calib.write_text("", encoding="utf-8")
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
    desk, orig = _swap_projection(
        FileDeskProjection(
            decay_alert_path=decay, calibration_alert_path=calib, routine_alert_path=routine
        )
    )
    try:
        resp = _client().get("/api/reports/desk/health", params={"hours": 24})
    finally:
        desk._projection = orig
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2  # future-dated + recent; old 2000 excluded
    assert body["by_kind"]["decay"] == 1
    assert body["by_kind"]["routine"] == 1
    assert body["by_level"]["error"] == 1
    assert body["by_level"]["info"] == 1


def test_desk_decay_returns_latest_for_book(tmp_path: Path) -> None:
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
    desk, orig = _swap_projection(FileDeskProjection(decay_alert_path=path))
    try:
        resp = _client().get("/api/reports/desk/decay", params={"book_id": "bk"})
    finally:
        desk._projection = orig
    assert resp.status_code == 200
    body = resp.json()
    assert body["verdict"] == "fail"
    assert body["who_loses"] == "OOS Sharpe eroded"
    assert body["next_action"].startswith("archive REJECT")
    assert body["blocked_by"] == ["oos_decay"]


def test_desk_decay_missing_book_degrades(tmp_path: Path) -> None:
    desk, orig = _swap_projection(FileDeskProjection(decay_alert_path=tmp_path / "none.jsonl"))
    try:
        resp = _client().get("/api/reports/desk/decay", params={"book_id": "ghost"})
    finally:
        desk._projection = orig
    assert resp.status_code == 200
    body = resp.json()
    assert body["verdict"] == "warn"
    assert body["source"] == "empty"


def test_desk_calibration_returns_latest_for_book(tmp_path: Path) -> None:
    path = tmp_path / "calibration_alerts.jsonl"
    lines = [
        {
            "kind": "calibration",
            "level": "info",
            "data": {
                "book_id": "bk",
                "verdict": "ok",
                "who_loses": "calibration within band",
                "next_action": "OK — continue track",
                "blocked_by": [],
                "median_ratio": 1.02,
                "frac_outside_band": 0.0,
                "n_periods": 4,
                "family": "xs_mom",
            },
        },
        {
            "kind": "calibration",
            "level": "error",
            "data": {
                "book_id": "bk",
                "verdict": "fail",
                "who_loses": "risk model understates vol (median ratio=1.90)",
                "next_action": "inspect FactorModel / propose_transient_factor (F5)",
                "blocked_by": ["median_ratio"],
                "median_ratio": 1.9,
                "frac_outside_band": 1.0,
                "n_periods": 3,
                "family": "xs_mom",
            },
        },
    ]
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    desk, orig = _swap_projection(FileDeskProjection(calibration_alert_path=path))
    try:
        resp = _client().get("/api/reports/desk/calibration", params={"book_id": "bk"})
    finally:
        desk._projection = orig
    assert resp.status_code == 200
    body = resp.json()
    assert body["verdict"] == "fail"
    assert "understates" in body["who_loses"]
    assert body["blocked_by"] == ["median_ratio"]
    assert body["median_ratio"] == 1.9
    assert body["family"] == "xs_mom"
    assert body["source"] == "calibration_alerts"


def test_desk_calibration_missing_book_degrades(tmp_path: Path) -> None:
    desk, orig = _swap_projection(
        FileDeskProjection(calibration_alert_path=tmp_path / "none.jsonl")
    )
    try:
        resp = _client().get("/api/reports/desk/calibration", params={"book_id": "ghost"})
    finally:
        desk._projection = orig
    assert resp.status_code == 200
    body = resp.json()
    assert body["verdict"] == "warn"
    assert body["source"] == "empty"


def test_desk_health_includes_calibration_alerts(tmp_path: Path) -> None:
    decay = tmp_path / "decay_alerts.jsonl"
    calib = tmp_path / "calibration_alerts.jsonl"
    routine = tmp_path / "routine_alerts.jsonl"
    decay.write_text("", encoding="utf-8")
    routine.write_text("", encoding="utf-8")
    calib.write_text(
        json.dumps(
            {
                "kind": "calibration",
                "title": "FAIL — b1",
                "level": "error",
                "ts": "2099-01-01T00:00:00+00:00",
                "data": {"book_id": "b1", "verdict": "fail"},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    desk, orig = _swap_projection(
        FileDeskProjection(
            decay_alert_path=decay, calibration_alert_path=calib, routine_alert_path=routine
        )
    )
    try:
        resp = _client().get("/api/reports/desk/health", params={"hours": 24})
    finally:
        desk._projection = orig
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["by_kind"]["calibration"] == 1
    assert body["by_level"]["error"] == 1
    assert "calibration" in body["calibration_path"]


def test_desk_report_card_empty_ledger(tmp_path: Path) -> None:
    desk, orig = _swap_projection(FileDeskProjection(ledger_root=tmp_path / "no-ledger"))
    try:
        resp = _client().get("/api/reports/desk/report-card", params={"family": "x"})
    finally:
        desk._projection = orig
    assert resp.status_code == 200
    body = resp.json()
    assert body["family"] == "x"
    assert body["n_trials"] == 0
    assert "no ledger" in body["mechanism"] or "empty" in body["who_loses"]
