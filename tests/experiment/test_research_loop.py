"""Research-loop checkpoint/HITL — hermetic; no network, no real run_experiment.

qs-1yp.6 / G2.4: durable harvest→triage→propose→gate→promote→patrol wrapping
existing CLI. The state machine must NEVER invent PASS/REJECT — gate phase only
invokes the mapped CLI (``quant experiment`` → ``run_experiment``).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from quant.experiment.research_loop import (
    PHASES,
    CheckpointStore,
    HitlRequiredError,
    PhaseResult,
    ResearchLoop,
    UnknownPhaseError,
)


class RecordingRunner:
    """Injected CLI runner: records argv, returns scripted PhaseResult."""

    def __init__(self, results: dict[str, PhaseResult] | None = None) -> None:
        self.calls: list[tuple[str, tuple[str, ...]]] = []
        self.results = results or {}

    def run(self, phase: str, argv: tuple[str, ...]) -> PhaseResult:
        self.calls.append((phase, argv))
        if phase in self.results:
            return self.results[phase]
        return PhaseResult(exit_code=0, stdout=f"ok:{phase}", meta={"argv": list(argv)})


def test_phases_are_canonical_funnel() -> None:
    assert PHASES == ("harvest", "triage", "propose", "gate", "promote", "patrol")


def test_new_loop_starts_at_harvest_pending(tmp_path: Path) -> None:
    loop = ResearchLoop(store=CheckpointStore(tmp_path / "ck.json"), runner=RecordingRunner())
    ck = loop.checkpoint()
    assert ck.phase == "harvest"
    assert ck.status == "pending"
    assert ck.history == []


def test_tick_runs_cli_and_checkpoints_durably(tmp_path: Path) -> None:
    path = tmp_path / "ck.json"
    runner = RecordingRunner()
    loop = ResearchLoop(store=CheckpointStore(path), runner=runner)
    ck = loop.tick()
    assert runner.calls == [("harvest", ("scout-harvest",))]
    assert ck.phase == "triage"  # harvest is not HITL → auto-advance
    assert ck.status == "pending"
    assert path.exists()
    # reload from disk = durable
    reloaded = ResearchLoop(store=CheckpointStore(path), runner=RecordingRunner())
    assert reloaded.checkpoint().phase == "triage"
    assert len(reloaded.checkpoint().history) == 1
    assert reloaded.checkpoint().history[0].phase == "harvest"
    assert reloaded.checkpoint().history[0].exit_code == 0


def test_hitl_phase_blocks_until_approve(tmp_path: Path) -> None:
    """triage is HITL: after CLI success, status=awaiting_hitl until approve()."""
    runner = RecordingRunner()
    loop = ResearchLoop(store=CheckpointStore(tmp_path / "ck.json"), runner=runner)
    loop.tick()  # harvest → triage pending
    ck = loop.tick()  # run triage CLI → awaiting_hitl
    assert ck.phase == "triage"
    assert ck.status == "awaiting_hitl"
    assert runner.calls[-1] == ("triage", ("triage-queue",))
    with pytest.raises(HitlRequiredError):
        loop.tick()  # must not skip HITL
    ck = loop.approve(note="human ok")
    assert ck.phase == "propose"
    assert ck.status == "pending"
    assert any(e.kind == "hitl_approve" for e in ck.history)


def test_gate_phase_has_no_cli_verb_and_parks_at_hitl(tmp_path: Path) -> None:
    """run_experiment has no CLI verb (toy `quant experiment` removed, qs-6yyk.3):

    gate must stay on the empty-argv HITL park like propose/promote/patrol — pointing it
    at a CLI that doesn't exist would be strictly worse (qs-fgat).
    """
    runner = RecordingRunner()
    loop = ResearchLoop(store=CheckpointStore(tmp_path / "ck.json"), runner=runner)
    # fast-forward to gate
    loop.tick()  # harvest
    loop.tick()  # triage → hitl
    loop.approve()
    # propose is HITL-external (no CLI) → awaiting_hitl; runner untouched
    n_calls = len(runner.calls)
    ck = loop.tick()
    assert ck.phase == "propose"
    assert ck.status == "awaiting_hitl"
    assert len(runner.calls) == n_calls
    loop.approve(note="jungle propose done externally")
    ck = loop.tick()  # gate has no CLI → parks at HITL, runner untouched
    assert ck.phase == "gate"
    assert ck.status == "awaiting_hitl"
    assert len(runner.calls) == n_calls
    loop.approve(note="run_experiment run externally via Python")
    ck = loop.checkpoint()
    assert ck.phase == "promote"
    assert ck.status == "pending"


def test_failed_cli_does_not_advance(tmp_path: Path) -> None:
    runner = RecordingRunner({"harvest": PhaseResult(exit_code=2, stdout="boom", meta={})})
    loop = ResearchLoop(store=CheckpointStore(tmp_path / "ck.json"), runner=runner)
    ck = loop.tick()
    assert ck.phase == "harvest"
    assert ck.status == "failed"
    assert ck.history[-1].exit_code == 2


def test_replay_returns_history_in_order(tmp_path: Path) -> None:
    loop = ResearchLoop(store=CheckpointStore(tmp_path / "ck.json"), runner=RecordingRunner())
    loop.tick()
    loop.tick()
    loop.approve(note="ok")
    events = loop.replay()
    assert [e.phase for e in events if e.kind == "phase_run"] == ["harvest", "triage"]
    assert any(e.kind == "hitl_approve" and e.phase == "triage" for e in events)


def test_unknown_phase_rejected() -> None:
    with pytest.raises(UnknownPhaseError):
        ResearchLoop.validate_phase("mutate")


def test_no_second_judgment_api_on_loop() -> None:
    """State machine must not expose PASS/REJECT / verdict helpers of its own."""
    banned = {"verdict", "pass", "reject", "judge", "score", "sharpe"}
    public = {n.lower() for n in dir(ResearchLoop) if not n.startswith("_")}
    assert not (public & banned)
