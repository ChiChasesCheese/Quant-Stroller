"""The health checker for the hook chain exists, but nothing ever runs it (qs-268j).

qs-indz landed ``.githooks/doctor.sh``, which **does** tell the three ``core.hooksPath`` shapes
apart: a relative value (good), an absolute path (pinned to one checkout), and the worst case --
a **copy** (``bd hooks install`` copies ``.githooks/*`` into ``.beads/hooks/`` and then points
``core.hooksPath`` there). The copy branch is decided by "is it a dispatcher" (``grep
hooks.d/<hook>``), and that criterion is right.

**What is missing is not the detector but a caller.** Across the whole repo the only references
to ``doctor.sh`` are two documentation mentions in ``.githooks/README.md``. So the health of this
chain is observed **only when someone remembers to type that command by hand** -- and this class
of failure is defined by "it looks configured", so nobody will remember.

A detector that only runs when remembered differs from no detector only in the wording of the
retrospective.

This probe pins the **wiring**: there must be an automatic entry point (a CI workflow or a
SessionStart hook) that executes it. The criterion accepts only a real **invocation**, not the
file name appearing in documentation -- the lesson of qs-e1nu.28: measure behaviour, not wording.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

#: Automatic entry points: CI workflows and the Claude Code SessionStart hook configuration.
_AUTOMATED_ENTRYPOINTS = (".github/workflows", ".claude/settings.json", "scripts")

#: "Running it" = executing with sh/bash, or appearing as a command at the start of a line.
#: Merely mentioning the file name (an explanation in a README) does not count.
_INVOCATION = re.compile(r"(?:sh|bash|\./)\s*\.?/?\.githooks/doctor\.sh")


def _files_under(roots: tuple[str, ...]) -> list[Path]:
    out: list[Path] = []
    for root in roots:
        p = Path(root)
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            out.extend(f for f in p.rglob("*") if f.is_file())
    return out


def _invocation_sites() -> list[str]:
    hits: list[str] = []
    for f in _files_under(_AUTOMATED_ENTRYPOINTS):
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if _INVOCATION.search(text):
            hits.append(str(f))
    return sorted(hits)


@pytest.mark.xfail(
    strict=True, reason="qs-268j: doctor.sh exists but no automatic entry point executes it"
)
def test_hook_chain_doctor_is_actually_wired_to_something() -> None:
    """Someone must call the health checker -- otherwise it is just a well-written document that
    never runs.
    """
    sites = _invocation_sites()
    assert sites, (
        "No CI workflow / SessionStart hook / script executes .githooks/doctor.sh -- the health "
        "of this chain is observed only when someone types the command by hand, and this class "
        "of failure is precisely the silent kind."
    )


def test_positive_control_the_criterion_separates_running_from_mentioning() -> None:
    """Positive control: the criterion must recognise a real invocation and let a bare mention pass.

    Without this, the claim above could be permanently red because the regex never matches -- a
    gate that cannot turn green is not a gate, it is a wall (tests/probes/README.md records this
    lesson).
    """
    assert _INVOCATION.search("sh .githooks/doctor.sh")
    assert _INVOCATION.search("  bash ./.githooks/doctor.sh || true")
    assert not _INVOCATION.search("见 `.githooks/doctor.sh` —— 体检这条链")
    assert not _INVOCATION.search("doctor.sh")


def test_the_detector_itself_still_distinguishes_a_copy() -> None:
    """Premise check: this ticket says "nobody calls it", not "the detector is broken".

    If the copy criterion itself ever disappears, that is a different defect and must not be
    masked by this ticket's red -- so the premise is pinned too, letting the two failures be
    told apart in the error report.
    """
    doctor = Path(".githooks/doctor.sh").read_text(encoding="utf-8")
    assert "hooks.d/$hook" in doctor, (
        "doctor.sh no longer identifies copies by the dispatcher criterion -- that is a different defect"
    )
