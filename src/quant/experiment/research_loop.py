"""Research OS state machine — durable checkpoint / HITL / replay wrapping CLI.

G2.4 / qs-1yp.6. LangGraph-*shaped* (explicit phases, checkpoint, HITL, replayable)
but **not** a LangGraph rewrite and **not** a second judgment API.

Phase runners invoke existing ``quant`` CLI verbs (or record an external step when
no CLI exists yet). PASS/REJECT still only come from ``run_experiment`` / ledger /
``promote`` — this module only tracks orchestration state and CLI exit codes.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol, cast

PhaseName = Literal["harvest", "triage", "propose", "gate", "promote", "patrol"]
LoopStatus = Literal["pending", "awaiting_hitl", "failed", "done"]
EventKind = Literal["phase_run", "hitl_approve"]

PHASES: tuple[PhaseName, ...] = (
    "harvest",
    "triage",
    "propose",
    "gate",
    "promote",
    "patrol",
)

# Existing CLI argv (after ``quant``). Empty = external step; tick() parks at HITL.
DEFAULT_PHASE_CLI: Mapping[PhaseName, tuple[str, ...]] = {
    "harvest": ("scout-harvest",),
    "triage": ("triage-queue",),
    "propose": (),  # jungle proposer — no dedicated CLI yet; complete via HITL
    "gate": ("experiment",),  # → run_experiment (sole research verdict path)
    "promote": (),  # promote() dual-gate — record completion via HITL
    "patrol": (),  # DecayMonitor daily patrol — record completion via HITL
}

# After a successful phase run, pause for human/agent before advancing.
HITL_PHASES: frozenset[PhaseName] = frozenset({"triage", "propose", "promote", "patrol"})


class HitlRequiredError(RuntimeError):
    """tick() called while the loop is waiting for :meth:`ResearchLoop.approve`."""


class UnknownPhaseError(ValueError):
    """Phase name is not in :data:`PHASES`."""


@dataclass(frozen=True)
class PhaseResult:
    """Outcome of invoking a phase CLI / external runner — not a research verdict."""

    exit_code: int
    stdout: str = ""
    meta: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class PhaseEvent:
    """Append-only audit event for replay."""

    kind: EventKind
    phase: PhaseName
    ts: str
    exit_code: int | None = None
    stdout: str = ""
    note: str = ""
    meta: dict[str, object] = field(default_factory=dict)


@dataclass
class Checkpoint:
    """Durable loop state (JSON on disk)."""

    run_id: str
    phase: PhaseName
    status: LoopStatus
    history: list[PhaseEvent] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "phase": self.phase,
            "status": self.status,
            "history": [asdict(e) for e in self.history],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Checkpoint:
        hist_raw = data.get("history", [])
        history: list[PhaseEvent] = []
        if isinstance(hist_raw, list):
            for row in hist_raw:
                if not isinstance(row, Mapping):
                    continue
                history.append(
                    PhaseEvent(
                        kind=cast(EventKind, row["kind"]),
                        phase=cast(PhaseName, row["phase"]),
                        ts=str(row["ts"]),
                        exit_code=cast(int | None, row.get("exit_code")),
                        stdout=str(row.get("stdout", "")),
                        note=str(row.get("note", "")),
                        meta=dict(row["meta"]) if isinstance(row.get("meta"), Mapping) else {},
                    )
                )
        return cls(
            run_id=str(data["run_id"]),
            phase=cast(PhaseName, data["phase"]),
            status=cast(LoopStatus, data["status"]),
            history=history,
        )


class PhaseRunner(Protocol):
    """Invokes existing CLI (or a test double). Must not invent research verdicts."""

    def run(self, phase: str, argv: tuple[str, ...]) -> PhaseResult: ...


class CheckpointStore:
    """JSON file checkpoint — crash-safe enough for propshop orchestration."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    def load(self) -> Checkpoint | None:
        if not self.path.exists():
            return None
        return Checkpoint.from_dict(json.loads(self.path.read_text(encoding="utf-8")))

    def save(self, checkpoint: Checkpoint) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(checkpoint.to_dict(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        tmp.replace(self.path)


def _now_iso() -> str:
    return datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _next_phase(phase: PhaseName) -> PhaseName | None:
    idx = PHASES.index(phase)
    if idx + 1 >= len(PHASES):
        return None
    return PHASES[idx + 1]


class ClickPhaseRunner:
    """In-process ``quant`` CLI invoker — wraps existing click commands, no new judgment."""

    def run(self, phase: str, argv: tuple[str, ...]) -> PhaseResult:
        from click.testing import CliRunner

        from quant.cli import cli

        result = CliRunner().invoke(cli, list(argv), catch_exceptions=True)
        code = 0 if result.exit_code is None else int(result.exit_code)
        meta: dict[str, object] = {"phase": phase}
        if result.exception is not None:
            meta["exception"] = repr(result.exception)
        return PhaseResult(exit_code=code, stdout=result.output or "", meta=meta)


class ResearchLoop:
    """Thin harvest→…→patrol orchestrator with durable checkpoint + HITL gates."""

    def __init__(
        self,
        *,
        store: CheckpointStore,
        runner: PhaseRunner,
        phase_cli: Mapping[PhaseName, tuple[str, ...]] | None = None,
        hitl_phases: frozenset[PhaseName] | None = None,
        run_id: str | None = None,
    ) -> None:
        self.store = store
        self.runner = runner
        self.phase_cli: Mapping[PhaseName, tuple[str, ...]] = phase_cli or DEFAULT_PHASE_CLI
        self.hitl_phases = hitl_phases if hitl_phases is not None else HITL_PHASES
        existing = store.load()
        if existing is not None:
            self._ck = existing
        else:
            self._ck = Checkpoint(
                run_id=run_id or f"research-{_now_iso()}",
                phase="harvest",
                status="pending",
            )
            self.store.save(self._ck)

    @staticmethod
    def validate_phase(name: str) -> PhaseName:
        for phase in PHASES:
            if phase == name:
                return phase
        raise UnknownPhaseError(f"unknown phase {name!r}; expected one of {PHASES}")

    def checkpoint(self) -> Checkpoint:
        return self._ck

    def replay(self) -> list[PhaseEvent]:
        """Return append-only history (replay / audit)."""
        return list(self._ck.history)

    def tick(self) -> Checkpoint:
        """Run the current phase once (CLI or external), then HITL-park or advance."""
        if self._ck.status == "awaiting_hitl":
            raise HitlRequiredError(
                f"phase {self._ck.phase!r} awaits HITL approve(); refuse to tick past it"
            )
        if self._ck.status == "done":
            return self._ck
        if self._ck.status == "failed":
            # allow retry of the same phase
            self._ck.status = "pending"

        phase = self._ck.phase
        argv = tuple(self.phase_cli.get(phase, ()))

        if not argv:
            # No CLI yet — park at HITL so an agent/human records external completion.
            self._ck.status = "awaiting_hitl"
            self.store.save(self._ck)
            return self._ck

        result = self.runner.run(phase, argv)
        event = PhaseEvent(
            kind="phase_run",
            phase=phase,
            ts=_now_iso(),
            exit_code=result.exit_code,
            stdout=result.stdout,
            meta=dict(result.meta),
        )
        self._ck.history.append(event)

        if result.exit_code != 0:
            self._ck.status = "failed"
            self.store.save(self._ck)
            return self._ck

        if phase in self.hitl_phases:
            self._ck.status = "awaiting_hitl"
            self.store.save(self._ck)
            return self._ck

        return self._advance()

    def approve(self, note: str = "") -> Checkpoint:
        """HITL gate: human/agent acknowledges the phase and advances the funnel."""
        if self._ck.status != "awaiting_hitl":
            raise HitlRequiredError(
                f"approve() only valid in awaiting_hitl (got status={self._ck.status!r})"
            )
        self._ck.history.append(
            PhaseEvent(
                kind="hitl_approve",
                phase=self._ck.phase,
                ts=_now_iso(),
                note=note,
            )
        )
        return self._advance()

    def _advance(self) -> Checkpoint:
        nxt = _next_phase(self._ck.phase)
        if nxt is None:
            self._ck.status = "done"
            self.store.save(self._ck)
            return self._ck
        self._ck.phase = nxt
        self._ck.status = "pending"
        self.store.save(self._ck)
        return self._ck
