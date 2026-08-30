"""Spec for the macroflow (global liquidity monitor) endpoints — offline TestClient."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_panel_endpoint_returns_groups_and_a_feature_frame() -> None:
    resp = _client().get("/api/reports/macroflow/panel", params={"features": "netliq_chg_63"})

    assert resp.status_code == 200
    body = resp.json()
    assert "liquidity" in body["groups"]
    assert "netliq_chg_63" in body["groups"]["liquidity"]
    assert set(body["panel"]["series"]) == {"netliq_chg_63"}
    assert len(body["panel"]["index"]) == len(body["panel"]["series"]["netliq_chg_63"])


def test_panel_endpoint_defaults_to_a_headline_selection() -> None:
    resp = _client().get("/api/reports/macroflow/panel")

    assert resp.status_code == 200
    assert len(resp.json()["panel"]["series"]) > 0


def test_panel_endpoint_unknown_feature_is_safe_200() -> None:
    resp = _client().get("/api/reports/macroflow/panel", params={"features": "NOPE"})

    assert resp.status_code == 200
    assert resp.json()["panel"] == {"index": [], "series": {}}


def test_latest_endpoint_serves_the_published_snapshot() -> None:
    resp = _client().get("/api/reports/macroflow/latest")

    assert resp.status_code == 200
    body = resp.json()
    assert body["run_id"]
    assert body["latest_date"]
    assert body["n_trials"] >= 1
    assert len(body["metrics"]) >= 1
    row = body["metrics"][0]
    assert {"model", "target", "ic", "ic_nonoverlap", "r2_oos", "hit_rate"} <= set(row)
    assert body["latest_features"]
    assert isinstance(body["target_names"], dict)


def test_latest_endpoint_is_safe_200_without_a_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A checkout that has never run `quant macroflow train` still renders the page."""
    import quant.web.routers.macroflow as mod

    monkeypatch.setattr(mod, "SNAPSHOT", tmp_path / "missing.json")
    resp = _client().get("/api/reports/macroflow/latest")

    assert resp.status_code == 200
    body = resp.json()
    assert body["run_id"] is None
    assert body["metrics"] == []


def test_latest_endpoint_reports_the_volatility_control_row() -> None:
    """spx_fwd_rv is the control target: the page must be able to show it apart from returns."""
    resp = _client().get("/api/reports/macroflow/latest")

    body = resp.json()
    targets = {m["target"] for m in body["metrics"]}
    assert "spx_fwd_rv" in targets
    assert json.dumps(body)  # payload is JSON-serializable (no NaN leaking through)


def test_state_endpoint_serves_gauges_and_realized_flows() -> None:
    resp = _client().get("/api/reports/macroflow/state")

    assert resp.status_code == 200
    body = resp.json()
    assert body["asof"]
    assert "net_liquidity" in body["gauges"]
    g = body["gauges"]["net_liquidity"]
    assert g["label"] and g["group"] == "liquidity"
    assert {"value", "percentile", "change", "change_days", "direction", "easier"} <= set(g)
    keys = {r["key"] for r in body["realized"]}
    assert {"em_vs_us", "credit_vs_duration", "crypto_vs_equity"} <= keys
    row = body["realized"][0]
    assert {"label", "long_leg", "short_leg", "r_1m", "r_3m", "r_12m", "note"} <= set(row)


def test_state_endpoint_is_json_safe() -> None:
    """NaN would break JSON.parse in the browser; missing readings must serialize as null."""
    body = _client().get("/api/reports/macroflow/state").json()
    assert json.dumps(body)
    for g in body["gauges"].values():
        assert g["percentile"] is None or 0.0 <= g["percentile"] <= 1.0
