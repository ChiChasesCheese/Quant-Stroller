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
        "quant.experiment.commands.ClickPhaseRunner.run",
        return_value=PhaseResult(exit_code=0, stdout="harvested", meta={}),
    ) as run:
        result = CliRunner().invoke(cli, ["research-loop", "tick", "--checkpoint", str(ck)])
    assert result.exit_code == 0, result.output
    run.assert_called_once_with("harvest", ("scout-harvest",))
    assert "triage" in result.output  # auto-advanced past non-HITL harvest


def test_the_phase_runner_really_dispatches_through_the_root_group() -> None:
    """``ClickPhaseRunner.run`` unpatched — the one behavioural change in qs-e1nu.11.

    It used to close over the module-level ``cli`` in ``quant.cli``; it now takes the root
    group as a constructor argument, which is what lets it live in ``quant.experiment``
    without inverting the tiers spine (#439). Every other test in this file patches
    ``.run``, so nothing else would notice if the group it received were the wrong object —
    an empty group, say, would answer every verb with exit code 2 and the loop would simply
    record "failed" forever.

    ``data-contracts`` is the probe verb: offline, fast, and it prints something only a real
    dispatch through the real root group can produce.
    """
    from quant.experiment.commands import ClickPhaseRunner

    runner = ClickPhaseRunner(cli)

    ok = runner.run("probe", ("data-contracts",))
    assert ok.exit_code == 0, ok.stdout
    assert "data catalog" in ok.stdout
    assert ok.meta["phase"] == "probe"

    # positive control: the same runner on a verb the group does not have. Without this,
    # a runner wired to an empty group would look identical to a working one on the line
    # above if `data-contracts` ever started passing for an unrelated reason.
    missing = runner.run("probe", ("no-such-verb",))
    assert missing.exit_code == 2, missing.stdout


def test_every_wired_phase_argv_names_a_real_cli_command() -> None:
    """A phase may only be wired to a verb ``quant`` actually has (qs-fgat).

    ``ClickPhaseRunner`` invokes ``cli`` with the mapped argv, and click answers an unknown
    verb with exit code 2 — which ``ResearchLoop.tick`` records as ``status="failed"``. So
    pointing a phase at a CLI that was never built is strictly worse than the empty-argv HITL
    park it would replace: the loop stops advancing instead of waiting for a human.
    Phases whose deep entry has no CLI yet (``propose`` / ``promote`` / ``patrol``) must stay
    empty until the verb exists, and this guard is what makes that a red test, not a review note.
    """
    import click

    from quant.experiment.research_loop import DEFAULT_PHASE_CLI

    ctx = click.Context(cli)
    for phase, argv in DEFAULT_PHASE_CLI.items():
        if not argv:
            continue
        assert cli.get_command(ctx, argv[0]) is not None, (
            f"phase {phase!r} is wired to `quant {argv[0]}`, which does not exist"
        )
