"""qs-e1nu.22: two gaps in the probe gate itself -- it guards every defect ticket, nothing guards it.

Both come from measurements made in qs-e1nu.19 (PR #642), and both are holes in the ADR-0012
infrastructure itself:

1. **`probe_path` cannot hold a ticket id containing a dot.** It only replaces ``-`` with ``_``,
   so ``qs-e1nu.19`` maps to ``test_qs_e1nu.19.py`` -- pytest derives the module name from the
   basename and then ``import_module``s it, so ``test_qs_e1nu.19`` is read as "module ``19``
   under package ``test_qs_e1nu``"; measured result: ``ModuleNotFoundError``.
   Harmless today (the gate only gates ``bug`` tickets, and dotted ids are currently all
   ``task``), but it is a time-delayed dud: the day a dotted **defect** ticket appears, the
   gate would report ``missing`` while demanding a **file name pytest cannot load** -- the only
   way out is to bypass the gate.
   The hand-written precedent (``tests/probes/test_qs_e1nu_19.py``) already wrote the dot as an
   underscore, so the direction of the fix is **make the code catch up with the precedent**, not
   the other way round.

2. **A `Skipped` escape silently mutes a probe.** A ``strict=True`` xfail adjudicates only two
   outcomes: red (absorbed) and green (XPASS, which forces you to close out). **``skipped`` is
   the one outcome it ignores** -- a probe that can turn itself into a skip is a quiet green row
   on CI forever. And ``Skipped`` inherits from ``BaseException``, not ``Exception``, so
   ``pytest.raises(SomeError)`` cannot catch it: this is exactly the shape in the body of the
   qs-e1nu.19 probe (see the in-place translation at lines 141-148 of that file).
   Before the fix, ``_probe_shape`` only checked the xfail shape on the AST and knew nothing
   about "turns itself into a skip" -- qs-ge8a's failure mode (a detector that never had the
   power to answer correctly) came back in new clothes.

What the two have in common: the gate looks green while the thing it guards is gone.

For the fix see ``src/quant/probes.py`` (the normalization in ``probe_path``, ``silent_skips``
in ``probe_shape``) and ``tests/probes/conftest.py`` (an outcome-level guard, covering the half
the AST cannot see). Every claim in this file has turned green with the fix and its ``xfail``
has been removed -- the red version is in the commit history, and the file is now a regression
guard.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

from quant.probes import audit_probes, probe_path

_REPO_ROOT = Path(__file__).resolve().parents[2]

# A well-shaped probe: it has a strict-xfail claim and a positive control. Each "mute probe"
# sample below changes exactly one thing on top of it -- so if the gate reports a problem, it
# must be that one thing and not some other shape defect.
_WELL_FORMED = """
import pytest

@pytest.mark.xfail(strict=True, reason="qs-aaa: the defect")
def test_the_defect_is_gone() -> None:
    assert False

def test_the_detector_fires_positive_control() -> None:
    assert True
"""

# Mute-probe sample one: a bare catch of `BaseException`. The probe's verdict is itself a
# `BaseException` -- `Skipped` and the `Failed` raised by `pytest.fail()` are both not subclasses
# of `Exception`. A control that swallows BaseException can never go red, and the whole point of
# a positive control is "it really does fire".
_SWALLOWS_BASEEXCEPTION = """
import pytest

@pytest.mark.xfail(strict=True, reason="qs-aaa: the defect")
def test_the_defect_is_gone() -> None:
    assert False

def test_the_detector_fires_positive_control() -> None:
    try:
        assert False
    except BaseException:
        pass
"""

# Mute-probe sample two: a module-level skip. The whole file vanishes at once -- claim and
# control alike stop executing, while the gate, reading the AST, still sees a perfectly shaped
# probe.
_MODULE_LEVEL_SKIP = """
import pytest

pytest.skip("需要 fornax 数据面", allow_module_level=True)

@pytest.mark.xfail(strict=True, reason="qs-aaa: the defect")
def test_the_defect_is_gone() -> None:
    assert False

def test_the_detector_fires_positive_control() -> None:
    assert True
"""

# Mute-probe sample three: `skipif` on top of the claim. skip is settled before xfail, so on a
# machine missing some environment variable the claim is **never adjudicated** -- and CI is
# exactly that machine.
_SKIPIF_ON_THE_CLAIM = """
import os
import pytest

@pytest.mark.skipif(not os.environ.get("EODHD_API_KEY"), reason="没 key")
@pytest.mark.xfail(strict=True, reason="qs-aaa: the defect")
def test_the_defect_is_gone() -> None:
    assert False

def test_the_detector_fires_positive_control() -> None:
    assert True
"""

# Mute-probe sample four: the claim body calls `pytest.skip()` itself. A probe that decides at
# runtime "I can't run today" is a permanent exemption that needs nobody's signature.
_SKIP_INSIDE_THE_CLAIM = """
import pytest

@pytest.mark.xfail(strict=True, reason="qs-aaa: the defect")
def test_the_defect_is_gone() -> None:
    if not _fixture_available():
        pytest.skip("装不上")
    assert False

def test_the_detector_fires_positive_control() -> None:
    assert True
"""

_DUMB_PROBES = {
    "swallows-baseexception": _SWALLOWS_BASEEXCEPTION,
    "module-level-skip": _MODULE_LEVEL_SKIP,
    "skipif-on-the-claim": _SKIPIF_ON_THE_CLAIM,
    "skip-inside-the-claim": _SKIP_INSIDE_THE_CLAIM,
}


def _repo_with_one_open_bug(tmp_path: Path, ticket: str) -> Path:
    """A minimal repo holding only the ticket mirror -- the gate reads it when ``bd`` is absent,
    so the test does not depend on the dev machine's state."""
    d = tmp_path / "repo"
    (d / "research" / "backlog").mkdir(parents=True)
    (d / "research" / "backlog" / "tickets.jsonl").write_text(
        f'{{"id": "{ticket}", "issue_type": "bug", "status": "open", "title": "{ticket}"}}',
        encoding="utf-8",
    )
    (d / "tests" / "probes").mkdir(parents=True)
    return d


# --------------------------------------------------------------------------------------
# Claim one: a dotted ticket id must map to a file name pytest can load
# (turned green by this ticket's fix and the xfail removed -- the red version is in the commit
# history, and the test is now a regression guard)
# --------------------------------------------------------------------------------------


def test_a_dotted_ticket_id_maps_to_an_importable_filename() -> None:
    """The criterion is ``stem.isidentifier()``, because that **is** pytest's requirement (see the
    positive control below): the default import mode derives the module name from the basename,
    and a dot in a module name is a package separator, not a character."""
    assert probe_path("qs-x.1").stem.isidentifier(), (
        f"probe_path produced {probe_path('qs-x.1').name} -- pytest cannot collect this file name"
    )


def test_the_gate_finds_the_probe_a_dotted_ticket_already_has(tmp_path: Path) -> None:
    """Backward compatibility: the ``missing`` verdict must recognize underscore names that
    **already exist**.

    Fixing ``probe_path`` without aligning ``audit_probes`` would create a worse situation than
    today: the probe is written and sits at the hand-written precedent's location, yet the gate
    still reports "probe missing" -- a gate that is always lit for finished work only teaches
    readers to ignore it.
    """
    r = _repo_with_one_open_bug(tmp_path, "qs-x.1")
    (r / "tests" / "probes" / "test_qs_x_1.py").write_text(_WELL_FORMED, encoding="utf-8")

    kinds = {g.kind for g in audit_probes(root=r, allow=frozenset())}

    assert "missing" not in kinds, (
        "the probe is at the underscore-named location, yet the gate says it does not exist"
    )


def test_the_dotted_precedent_maps_onto_the_file_the_repo_actually_has() -> None:
    """The hardest one: the precedent file that **really exists** in the repo must be exactly the
    one ``probe_path`` computes.

    ``tests/probes/test_qs_e1nu_19.py`` was written by hand before this rule existed, and wrote
    the dot as an underscore. Pinning it = pinning the direction "the code catches up with the
    precedent" -- any other normalization (dropping the dot, swapping in a hyphen) turns this
    red, and that is exactly the moment to stop.
    """
    precedent = _REPO_ROOT / "tests" / "probes" / "test_qs_e1nu_19.py"
    assert precedent.is_file(), (
        "the precedent file is gone -- this assertion lost its anchor; first find out where it went"
    )

    assert probe_path("qs-e1nu.19", root=_REPO_ROOT) == precedent


# --------------------------------------------------------------------------------------
# Claim two: a probe that can turn itself into a skip must be reported by the gate
# (same as above: turned green, xfail removed)
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize("shape", sorted(_DUMB_PROBES), ids=sorted(_DUMB_PROBES))
def test_the_gate_reports_a_probe_that_can_silence_itself(shape: str, tmp_path: Path) -> None:
    """Four shapes, one common outcome: the probe's outcome becomes ``skipped``, which a strict
    xfail does not handle.

    Before the fix, ``_probe_shape`` only asked "is there a strict-xfail claim / is there a
    positive control", and all four samples answer "yes" to both -- under that gate they used to
    be full-marks probes.
    """
    r = _repo_with_one_open_bug(tmp_path, "qs-aaa")
    probe_path("qs-aaa", root=r).write_text(_DUMB_PROBES[shape], encoding="utf-8")

    kinds = {g.kind for g in audit_probes(root=r, allow=frozenset())}

    assert "silent-skip" in kinds, (
        f"{shape}: a probe that can turn itself into a skip was judged compliant by the gate"
    )


# --------------------------------------------------------------------------------------
# Positive controls
# --------------------------------------------------------------------------------------


def test_a_dotted_module_name_is_really_unimportable_positive_control(tmp_path: Path) -> None:
    """The detector really fires -- and fires on **the real thing**, not on my imagination of
    pytest.

    This reproduces exactly the step pytest's default import mode takes: use the basename as the
    module name and ``import_module`` it. The reason ``isidentifier()`` is the right criterion
    is in this assertion.
    """
    (tmp_path / "test_dotted.1.py").write_text(
        "def test_x() -> None:\n    pass\n", encoding="utf-8"
    )
    sys.path.insert(0, str(tmp_path))
    try:
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module("test_dotted.1")
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop("test_dotted", None)


def test_a_dot_free_ticket_id_maps_unchanged_positive_control() -> None:
    """Pin the side the fix **must not** touch: all 17 existing probe file names in the repo map
    from ids without dots, and accepting one more character in the normalization must not change
    any of them in passing."""
    assert (
        probe_path("qs-aaa", root=_REPO_ROOT) == _REPO_ROOT / "tests" / "probes" / "test_qs_aaa.py"
    )

    on_disk = sorted(p.name for p in (_REPO_ROOT / "tests" / "probes").glob("test_*.py"))
    assert on_disk, (
        "the probe directory is empty -- the assertion below would become vacuously true"
    )
    assert all(Path(name).stem.isidentifier() for name in on_disk), on_disk


def test_the_most_skip_entangled_real_probe_is_not_flagged_positive_control(tmp_path: Path) -> None:
    """The false-positive-direction control, using the **real probe most entangled with skip** in
    the repo as the sample.

    ``test_qs_e1nu_19.py`` has an in-place translation of ``except pytest.skip.Exception``, four
    ``pytest.raises(pytest.skip.Exception)``, and an assertion directly on the inheritance
    relationship of ``Skipped`` -- it is the model for **handling** Skipped correctly. If the new
    criterion judged it a mute probe, the gate's first victim would be the only correctly written
    precedent in the repo.

    Its own xfail was removed with the qs-e1nu.19 fix (the claim turned green), so ``no-claim``
    is expected; only ``silent-skip`` must not appear.
    """
    source = (_REPO_ROOT / "tests" / "probes" / "test_qs_e1nu_19.py").read_text(encoding="utf-8")
    r = _repo_with_one_open_bug(tmp_path, "qs-aaa")
    probe_path("qs-aaa", root=r).write_text(source, encoding="utf-8")

    kinds = {g.kind for g in audit_probes(root=r, allow=frozenset())}

    assert kinds <= {"no-claim"}, f"a compliant probe was falsely flagged: {sorted(kinds)}"
