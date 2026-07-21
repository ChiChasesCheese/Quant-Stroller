"""Research OS funnel projection — triage / jungle·queue / promote (read-only).

Hermetic: empty roots → 200 zeros; fixture dirs → counted depths & funnel stages.
Never exercises promote / apply_verdict / run_queue write verbs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient

from quant.web.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_research_os_empty_roots_is_safe_200(tmp_path: Path) -> None:
    import quant.web.routers.research_os as ros

    orig = (ros._IDEAS_ROOT, ros._JUNGLE_DIR, ros._LEDGER_ROOT)
    ros._IDEAS_ROOT = tmp_path / "ideas"
    ros._JUNGLE_DIR = tmp_path / "jungle"
    ros._LEDGER_ROOT = tmp_path / "ledger"
    try:
        resp = _client().get("/api/reports/research-os")
    finally:
        ros._IDEAS_ROOT, ros._JUNGLE_DIR, ros._LEDGER_ROOT = orig

    assert resp.status_code == 200
    body = resp.json()
    assert body["triage"]["queue_depth"] == 0
    assert body["triage"]["raw_count"] == 0
    assert body["triage"]["verdict_count"] == 0
    assert body["recent_runs"] == []
    assert body["promote"]["candidates"] == 0
    assert body["promote"]["research_pass"] == 0
    assert body["promote"]["research_reject"] == 0
    assert body["promote"]["confirmed"] == 0


def test_research_os_fixture_projection(tmp_path: Path) -> None:
    import quant.web.routers.research_os as ros

    ideas = tmp_path / "ideas"
    (ideas / "raw").mkdir(parents=True)
    (ideas / "verdicts").mkdir(parents=True)
    for i, idea_id in enumerate(("aaa111", "bbb222", "ccc333")):
        (ideas / "raw" / f"{idea_id}.json").write_text(
            json.dumps(
                {
                    "idea_id": idea_id,
                    "source": "arxiv",
                    "title": f"idea {i}",
                    "url": f"https://example/{idea_id}",
                    "summary": "s",
                    "bucket": "structure_window",
                    "harvested_at": "2026-07-19",
                    "raw": {},
                }
            ),
            encoding="utf-8",
        )
    (ideas / "verdicts" / "aaa111.json").write_text(
        json.dumps(
            {
                "idea_id": "aaa111",
                "decision": "reject",
                "rationale": "no edge",
                "priority": None,
                "module": None,
                "title": "",
                "reviewer": "agent",
                "reviewed_at": "2026-07-19",
                "ticket_id": "",
            }
        ),
        encoding="utf-8",
    )

    jungle = tmp_path / "jungle"
    jungle.mkdir()
    (jungle / "aj_mine_fixture.json").write_text(
        json.dumps(
            {
                "market": "cn",
                "proposer": "mutation",
                "fsa": True,
                "iterations": 50,
                "zoo_size": 10,
                "gated": [
                    {"formula": "x", "verdict": "PASS", "sharpe": 1.0},
                    {"formula": "y", "verdict": "REJECT", "sharpe": 0.1},
                ],
            }
        ),
        encoding="utf-8",
    )

    ledger = tmp_path / "ledger"
    ledger.mkdir()
    pd.DataFrame(
        [
            {
                "exp_id": "aq_mom_1",
                "family": "aq_mom",
                "verdict": "REJECT",
                "sharpe": 0.1,
                "lookback": 5,
                "holding": 5,
                "n_trials": 2,
            },
            {
                "exp_id": "promotion_alpha_research",
                "family": "promotion",
                "verdict": "PASS",
                "sharpe": 1.2,
                "lookback": 20,
                "holding": 5,
                "n_trials": 3,
            },
            {
                "exp_id": "promotion_beta_research",
                "family": "promotion",
                "verdict": "REJECT",
                "sharpe": -0.2,
                "lookback": 20,
                "holding": 5,
                "n_trials": 3,
            },
            {
                "exp_id": "promotion_alpha_confirmed",
                "family": "promotion",
                "verdict": "PASS",
                "sharpe": 1.1,
                "lookback": 20,
                "holding": 5,
                "n_trials": 3,
            },
        ]
    ).to_parquet(ledger / "rows.parquet", index=False)

    orig = (ros._IDEAS_ROOT, ros._JUNGLE_DIR, ros._LEDGER_ROOT)
    ros._IDEAS_ROOT = ideas
    ros._JUNGLE_DIR = jungle
    ros._LEDGER_ROOT = ledger
    try:
        resp = _client().get("/api/reports/research-os")
    finally:
        ros._IDEAS_ROOT, ros._JUNGLE_DIR, ros._LEDGER_ROOT = orig

    assert resp.status_code == 200
    body = resp.json()
    assert body["triage"]["raw_count"] == 3
    assert body["triage"]["verdict_count"] == 1
    assert body["triage"]["queue_depth"] == 2  # raw - verdicts
    assert body["triage"]["verdicts_by_decision"]["reject"] == 1

    runs = body["recent_runs"]
    kinds = {r["kind"] for r in runs}
    assert "jungle" in kinds
    assert "queue" in kinds
    jungle_run = next(r for r in runs if r["kind"] == "jungle")
    assert jungle_run["label"] == "aj_mine_fixture"
    assert jungle_run["pass_count"] == 1
    assert jungle_run["reject_count"] == 1
    queue_run = next(r for r in runs if r["kind"] == "queue")
    assert queue_run["family"] == "aq_mom"
    assert queue_run["verdict"] == "REJECT"

    promo = body["promote"]
    assert promo["candidates"] == 3
    assert promo["research_pass"] == 2
    assert promo["research_reject"] == 1
    # confirmed = promotion rows whose exp_id ends with _confirmed (durable dual-gate mark)
    assert promo["confirmed"] == 1


def test_research_os_is_get_only() -> None:
    """No second write path: OpenAPI path must not expose POST/PUT/PATCH/DELETE."""
    openapi = create_app().openapi()
    path = openapi["paths"]["/api/reports/research-os"]
    assert "get" in path
    for method in ("post", "put", "patch", "delete"):
        assert method not in path
