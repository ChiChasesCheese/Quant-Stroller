"""Prefect scout-triage flow: cron/Prefect consumes triage-queue → verdict → apply."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from quant.scheduler.flows.daily import RoutineResult
from quant.scheduler.flows.triage import evaluate_triage_pass, triage_flow
from quant.scout.agent import TriageBatchResult
from quant.scout.models import ArxivPaper
from quant.scout.triage import RawIdea, load_verdicts, record_raw_idea


def _seed_formula(root: Path) -> RawIdea:
    from dataclasses import replace

    idea = RawIdea.from_arxiv(
        ArxivPaper(
            arxiv_id="2601.00999",
            title="Published factor cookbook",
            summary="formula space only",
            authors=("A",),
            categories=("q-fin.TR",),
            published="2026-07-01",
            updated="2026-07-01",
            url="https://arxiv.org/abs/2601.00999",
        ),
        harvested_at="2026-07-19",
    )
    idea = replace(idea, bucket="formula_space")
    record_raw_idea(idea, root=root)
    return idea


def test_evaluate_triage_pass_maps_to_routine_result(tmp_path: Path) -> None:
    _seed_formula(tmp_path)
    result = evaluate_triage_pass(
        root=tmp_path,
        reviewer="rubric",
        runner=lambda args: (_ for _ in ()).throw(AssertionError("no bd")),
        reviewed_at="2026-07-19",
    )
    assert isinstance(result, RoutineResult)
    assert result.name == "scout-triage"
    assert result.ok is True
    assert result.n_output == 1
    assert result.data["n_reject"] == 1
    assert result.data["reviewer"] == "rubric"
    # reject 留痕 on disk
    assert load_verdicts(root=tmp_path)


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_triage_flow_publishes_routine_alert(tmp_path: Path) -> None:
    alert = tmp_path / "routine_alerts.jsonl"
    fake = TriageBatchResult(
        n_queued=1,
        n_applied=1,
        n_accept=0,
        n_reject=1,
        n_hold=0,
        reviewer="rubric",
        results=[{"idea_id": "x", "decision": "reject", "ticket_id": ""}],
    )
    with patch("quant.scheduler.flows.triage.run_triage_agent", return_value=fake):
        out = triage_flow(
            root=str(tmp_path),
            reviewer="rubric",
            alert_path=str(alert),
            reviewed_at="2026-07-19",
        )
    assert out["n_reject"] == 1
    assert alert.exists()
    assert "scout-triage" in alert.read_text(encoding="utf-8")
