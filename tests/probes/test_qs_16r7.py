"""Eight tickets were closed on a branch that was never merged (qs-16r7).

ADR-0012 now guards two directions: the open direction (an open defect ticket must carry a
probe) and, added by qs-1kwa, the reverse (the probe of a closed defect ticket must not still
XFAIL). **Neither catches this class** -- these tickets never had a probe, their close_reason is
prose, and nothing verifies that the deliverable that prose names actually reached main.

Measured (2026-08-30, checked against origin/main):

    git merge-base --is-ancestor 7844edcc origin/main ; echo $?   # -> 1 (not an ancestor)
    git branch -a --contains 7844edcc                            # -> only origin/feat/scout-fanout-qs-i2c

Commit ``7844edcc`` ("feat(scout): fan-out pods + baseline readiness evidence") added about 1,500
lines; eight tickets were closed on 2026-07-18/19 on the strength of it, and it was never merged.
qs-zadr is a ninth case of the same shape (qs-1kwa filed a ticket for it), so this is not an
isolated incident but a systemic one.

**Why the criterion pins concrete symbols instead of a generic "close_reason must be verifiable"
gate**: I measured the latter, and none of three formulations works. The numbers are recorded
here so the next person need not redo it (over the 374 closed tickets):

* **Path tokens** (``src/...py`` / ``tests/...py``): hit only 1 ticket, and it is a **false
  positive** -- qs-e1nu.11's close_reason names ``src/quant/reports.py``, which is the old path
  it **itself** renamed away. It catches none of the eight, because they name symbols, not paths.
* **Symbol existence** (is a snake_case / CamelCase token defined at HEAD): catches 6 of the 8,
  but also flags **101/374 (27%)** -- parameter and directory names that legitimately appear in
  prose, such as ``GitHub``, ``max_repairs``, ``opening_qty``, ``data_contracts``, all hit.
  **A gate with 27% noise gets muted**, and then degrades into what qs-ge8a called "a detector
  that never answers the question".
* **Commit/PR number reachability**: near-zero noise, but of the eight only qs-16q cites a PR
  number. Coverage is too narrow.

So this probe does **not** pretend to be that generic gate; it pins **the one fact already
verified this time**, red in a specific way and green in a definite way: once
``origin/feat/scout-fanout-qs-i2c`` is merged per the verdict (or the eight tickets are
reopened), it turns green. The design of the generic gate is still unsolved -- see the notes of
qs-16r7, which is the remaining part of this ticket.
"""

from __future__ import annotations

import subprocess

import pytest

#: Deliverables named in close_reason that exist only on origin/feat/scout-fanout-qs-i2c.
#: Take the "definition", not the "mention": ``def``/``class``/module file name; a mention in
#: prose does not count.
_STRANDED_DELIVERABLES = {
    "qs-bc9": "rmt_denoise_cov",
    "qs-qst": "src/quant/experiment/tsbootstrap.py",
    "qs-9hf": "src/quant/alpha/clock_phase.py",
}


def _tracked_on_head() -> set[str]:
    out = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "HEAD"], capture_output=True, text=True, check=True
    )
    return set(out.stdout.splitlines())


def _defined_on_head(symbol: str) -> bool:
    """Whether this symbol is **defined** at HEAD (not merely mentioned in prose)."""
    out = subprocess.run(
        # POSIX ERE form: \s / \b are GNU extensions that macOS git grep does not know (the
        # positive control would be permanently red on a Mac)
        [
            "git",
            "grep",
            "-qE",
            rf"^[[:space:]]*(def|class)[[:space:]]+{symbol}([^A-Za-z0-9_]|$)",
            "HEAD",
            "--",
            "src",
            "tests",
        ],
        capture_output=True,
        text=True,
    )
    return out.returncode == 0


def _missing() -> dict[str, str]:
    tracked = _tracked_on_head()
    bad: dict[str, str] = {}
    for ticket, deliverable in _STRANDED_DELIVERABLES.items():
        present = deliverable in tracked if "/" in deliverable else _defined_on_head(deliverable)
        if not present:
            bad[ticket] = deliverable
    return bad


@pytest.mark.xfail(
    strict=True,
    reason="qs-16r7: eight tickets closed on origin/feat/scout-fanout-qs-i2c, a branch never merged into main",
)
def test_closed_tickets_deliverables_are_actually_on_head() -> None:
    """A ticket must not be closed on "I did X" when X exists only on an unmerged branch."""
    bad = _missing()
    assert not bad, (
        "These tickets are closed, but the deliverables named in close_reason do not exist at "
        f"HEAD -- they exist only on origin/feat/scout-fanout-qs-i2c: {bad}"
    )


def test_positive_control_the_criterion_sees_things_that_do_exist() -> None:
    """Positive control: the same criterion must judge a deliverable that **does exist** as
    existing.

    Without this, the claim above could be "red for no reason" because a git call failed or the
    criterion is constantly false -- exactly the shape this ticket exists to eliminate.
    """
    assert "src/quant/probes.py" in _tracked_on_head(), "criterion cannot see a file that exists"
    assert _defined_on_head("audit_probes"), "criterion cannot see a definition that exists"
    assert not _defined_on_head("qs16r7_symbol_that_never_existed"), (
        "criterion judges a nonexistent symbol as existing"
    )
