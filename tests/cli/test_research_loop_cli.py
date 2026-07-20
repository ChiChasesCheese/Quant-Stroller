"""CLI wiring for research-loop — hermetic; never hits scout/network."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner

from quant.cli import cli
from quant.experiment.research_loop import PhaseResult


def test_research_loop_status_creates_checkpoint(tmp_path: Path) -> None:
    ck = tmp_path / "loop.json"
    result = CliRunner().invoke(cli, ["research-loop", "status", "--checkpoint", str(ck)])
    assert result.exit_code == 0, result.output
    assert "harvest" in result.output
    assert ck.exists()


def test_research_loop_approve_rejects_when_not_awaiting_hitl(tmp_path: Path) -> None:
    ck = tmp_path / "loop.json"
    CliRunner().invoke(cli, ["research-loop", "status", "--checkpoint", str(ck)])
    result = CliRunner().invoke(cli, ["research-loop", "approve", "--checkpoint", str(ck)])
    assert result.exit_code != 0
    assert "awaiting_hitl" in result.output


def test_research_loop_tick_uses_click_runner_not_judgment(tmp_path: Path) -> None:
    ck = tmp_path / "loop.json"
    with patch(
        "quant.experiment.research_loop.ClickPhaseRunner.run",
        return_value=PhaseResult(exit_code=0, stdout="harvested", meta={}),
    ) as run:
        result = CliRunner().invoke(cli, ["research-loop", "tick", "--checkpoint", str(ck)])
    assert result.exit_code == 0, result.output
    run.assert_called_once_with("harvest", ("scout-harvest",))
    assert "triage" in result.output  # auto-advanced past non-HITL harvest
