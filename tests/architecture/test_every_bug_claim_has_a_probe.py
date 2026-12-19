"""Every defect claim must carry an executable falsification probe (ADR-0012).

In one architecture review, 3 of 8 claims were falsified and 2 more were corrected -- 62%. Each
falsified claim was one cheap falsification check away from being caught, and that check was not
run before the claim was reported. This file is the machine form of that rule.

Note that this file obeys the rule it tests: below there are both "the gate catches the problem"
cases and "the gate can stay green" cases. A gate that is always red is as useless as one that
is always green, and a test covering only one side cannot tell them apart.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import quant.probes as probes_mod
from quant.probes import (
    LEGACY_CLOSED_STILL_RED,
    LEGACY_UNPROBED_BUGS,
    STANDING_RED_MARKER,
    audit_probes,
    closed_bug_tickets,
    open_bug_tickets,
    probe_path,
    probe_shape,
    silent_skip_verdict,
    ticket_source,
    ticket_source_disagreement,
)

_CLAIM = """
import pytest

@pytest.mark.xfail(strict=True, reason="qs-x: the defect")
def test_the_defect_is_gone() -> None:
    assert False

def test_the_detector_fires_positive_control() -> None:
    assert True
"""

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _repo(tmp_path: Path, tickets: list[dict[str, str]]) -> Path:
    """A minimal repo with only the ticket mirror -- lets the gate be tested without bd."""
    d = tmp_path / "repo"
    (d / "research" / "backlog").mkdir(parents=True)
    (d / "research" / "backlog" / "tickets.jsonl").write_text(
        "\n".join(json.dumps(t) for t in tickets), encoding="utf-8"
    )
    (d / "tests" / "probes").mkdir(parents=True)
    return d


def _bug(tid: str, status: str = "open") -> dict[str, str]:
    return {"id": tid, "issue_type": "bug", "status": status, "title": tid}


def test_an_open_bug_without_a_probe_is_reported(tmp_path: Path) -> None:
    """Core contract: a probe that can go red must exist before a defect ticket is filed."""
    r = _repo(tmp_path, [_bug("qs-aaa")])

    (gap,) = audit_probes(root=r, allow=frozenset())

    assert (gap.ticket, gap.kind) == ("qs-aaa", "missing")


def test_a_probe_without_a_strict_xfail_claim_is_reported(tmp_path: Path) -> None:
    """A probe that exists but asserts nothing is worse than none -- it looks like a guard."""
    r = _repo(tmp_path, [_bug("qs-aaa")])
    probe_path("qs-aaa", root=r).write_text("def test_nothing() -> None:\n    assert True\n")

    kinds = {g.kind for g in audit_probes(root=r, allow=frozenset())}

    assert "no-claim" in kinds


def test_a_non_strict_xfail_does_not_count(tmp_path: Path) -> None:
    """A non-strict xfail does **not** go red when the defect is fixed, so nobody comes back
    to close the ticket -- the probe degrades into a permanent silent exemption."""
    r = _repo(tmp_path, [_bug("qs-aaa")])
    probe_path("qs-aaa", root=r).write_text(
        "import pytest\n\n"
        '@pytest.mark.xfail(reason="qs-aaa")\n'
        "def test_x() -> None:\n    assert False\n\n"
        "def test_positive_control() -> None:\n    assert True\n"
    )

    kinds = {g.kind for g in audit_probes(root=r, allow=frozenset())}

    assert "no-claim" in kinds


def test_a_probe_without_a_positive_control_is_reported(tmp_path: Path) -> None:
    """Lesson of qs-ge8a: a probe that cannot detect a known defect may have been measuring
    something else all along, while looking perfectly normal."""
    r = _repo(tmp_path, [_bug("qs-aaa")])
    probe_path("qs-aaa", root=r).write_text(
        "import pytest\n\n"
        '@pytest.mark.xfail(strict=True, reason="qs-aaa")\n'
        "def test_x() -> None:\n    assert False\n"
    )

    kinds = {g.kind for g in audit_probes(root=r, allow=frozenset())}

    assert kinds == {"no-control"}


def test_a_well_formed_probe_is_clean(tmp_path: Path) -> None:
    """A gate must be able to go green -- otherwise it is a wall, not a gate."""
    r = _repo(tmp_path, [_bug("qs-aaa")])
    probe_path("qs-aaa", root=r).write_text(_CLAIM)

    assert audit_probes(root=r, allow=frozenset()) == []


def test_only_bugs_are_gated(tmp_path: Path) -> None:
    """A task/feature is not a defect claim: it says "X should exist", not "X is broken".
    Demanding probes for them would keep this gate lit for all work in progress."""
    r = _repo(
        tmp_path,
        [
            {"id": "qs-t", "issue_type": "task", "status": "open", "title": "t"},
            {"id": "qs-f", "issue_type": "feature", "status": "open", "title": "f"},
        ],
    )

    assert audit_probes(root=r, allow=frozenset()) == []


def test_a_closed_bug_needs_nothing(tmp_path: Path) -> None:
    """Deleting the probe along with closing the ticket is a legitimate wrap-up -- this gate does not care."""
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])

    assert audit_probes(root=r, allow=frozenset()) == []


def test_the_allowlist_only_shrinks(tmp_path: Path) -> None:
    """A stale exemption is where the next omission hides -- a ticket that already has a probe
    but stays on the allowlist is reported. Same discipline as
    test_legacy_allowlist_only_shrinks / LEGACY_UNCHARGED_PODS."""
    r = _repo(tmp_path, [_bug("qs-aaa")])
    probe_path("qs-aaa", root=r).write_text(_CLAIM)

    (gap,) = audit_probes(root=r, allow=frozenset({"qs-aaa"}))

    assert gap.kind == "stale-allow"


def _verdict(headline: str, gaps: list[str]) -> str:
    """The failure text must say **which source answered for these tickets**, otherwise a false
    red cannot be localized in one read.

    Observed (qs-1kwa re-review): `bd` is the preferred source, and a dev machine's bd store can
    be frozen at the moment the session began -- after a PR merges, bd says the ticket is still
    open while the committed mirror says closed, so on the same clean tree someone with a stale
    bd sees red and CI (mirror only) sees green. **A stale source beats a fresh one**, and nothing
    in the message lets them conclude "the red is ticket data, not code". So this prints the
    source, its freshness, and any disagreement between the two sources.
    """
    lines = [headline, f"  票据取数口:{ticket_source()}"]
    for why, ids in ticket_source_disagreement().items():
        lines.append(f"  ⚠ bd disagrees with the committed mirror -- {why}: {', '.join(ids)}")
        lines.append(
            "    (refresh: scripts/refresh_ticket_mirror.sh; or bd dolt pull to catch the local bd up)"
        )
    lines.extend(f"  {g}" for g in gaps)
    return "\n".join(lines)


def test_the_shipped_allowlist_is_accurate() -> None:
    """Every entry on the shipped allowlist must **still have no probe right now**."""
    stale = [g.ticket for g in audit_probes(root=".") if g.kind == "stale-allow"]

    assert not stale, (
        f"These tickets already have probes; remove them from LEGACY_UNPROBED_BUGS: {stale}"
    )


def test_no_new_bug_ticket_escapes_the_gate() -> None:
    """Real state of this repo: every open defect ticket outside the allowlist must carry a probe.

    This guards "debt is visible but cannot grow" -- backfilling probes for the existing stock is
    each ticket's own work, but a **newly filed defect ticket must carry a probe on the spot**.
    """
    gaps = [str(g) for g in audit_probes(root=".") if g.kind != "stale-allow"]

    assert not gaps, _verdict("Defect claim has no executable probe (ADR-0012)", gaps)


def test_the_ticket_source_degrades_to_the_committed_mirror(tmp_path: Path) -> None:
    """Cloud CI cannot install bd. The gate must also work with only the committed mirror,
    otherwise it fails in the one place nobody can bypass."""
    r = _repo(tmp_path, [_bug("qs-mirror-only")])

    assert open_bug_tickets(root=r) == ["qs-mirror-only"]


# --------------------------------------------------------------------------------------
# Reverse direction: ticket closed, probe still red (qs-1kwa)
#
# The forward direction guards "a filed ticket must carry a probe" and fires on its own. The
# reverse direction **does not fire by itself**: a strict xfail passes while the defect is still
# there, so "closed but not fixed" is just a quiet green line in CI. qs-zadr was closed on the
# strength of a commit sitting on an unmerged branch, and the contradiction went unnoticed for
# 7 days -- the cases below are that missing gate, again tested on both sides: it must catch a
# false closure, and let through a named "deliberately left red" declaration and a ticket that
# has been wrapped up.
# --------------------------------------------------------------------------------------

_STANDING_RED_CLAIM = f"""
import pytest

@pytest.mark.xfail(strict=True, reason="{STANDING_RED_MARKER} qs-track: 留作迁移的强制收尾")
def test_the_defect_is_gone() -> None:
    assert False

def test_the_detector_fires_positive_control() -> None:
    assert True
"""

_HEALED_CLAIM = """
def test_the_defect_is_gone() -> None:
    assert True

def test_the_detector_fires_positive_control() -> None:
    assert True
"""


def test_a_closed_bug_whose_probe_is_still_xfailing_is_reported(tmp_path: Path) -> None:
    """Core contract (reverse direction): once the ticket is closed, the probe may not stay red.

    This is the qs-zadr shape -- the closing reason described a fix, and that fix sat on an
    unmerged branch.
    """
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    probe_path("qs-aaa", root=r).write_text(_CLAIM)

    (gap,) = audit_probes(root=r, allow=frozenset(), standing_red_allow={})

    assert (gap.ticket, gap.kind) == ("qs-aaa", "closed-still-red")
    assert "test_the_defect_is_gone" in gap.detail  # says **which** claim is still red


def test_a_standing_red_declaration_is_honoured(tmp_path: Path) -> None:
    """The gate must be able to go green: a "deliberately left red" probe is legitimate, provided
    it is **declared by name** and points at a tracking ticket.

    Without this exit the gate would also condemn a by-design forcing function like qs-shaj --
    exactly the qs-ge8a "judges everything wrong" failure mode.
    """
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    probe_path("qs-aaa", root=r).write_text(_STANDING_RED_CLAIM)

    assert audit_probes(root=r, allow=frozenset(), standing_red_allow={}) == []


def test_a_non_strict_reason_does_not_smuggle_a_standing_red(tmp_path: Path) -> None:
    """The declaration must live in ``reason``, not anywhere in the file -- a mention in a
    comment does not count."""
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    probe_path("qs-aaa", root=r).write_text(
        f"# {STANDING_RED_MARKER} qs-track: 我在注释里说了\n" + _CLAIM
    )

    (gap,) = audit_probes(root=r, allow=frozenset(), standing_red_allow={})

    assert gap.kind == "closed-still-red"


def test_a_closed_bug_whose_probe_went_green_is_clean(tmp_path: Path) -> None:
    """Normal wrap-up: fixed -> XPASS -> drop the marker -> close the ticket. The probe then
    stays as a regression guard, and the gate should have no objection."""
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    probe_path("qs-aaa", root=r).write_text(_HEALED_CLAIM)

    assert audit_probes(root=r, allow=frozenset(), standing_red_allow={}) == []


def test_an_open_bug_may_stay_red_positive_control(tmp_path: Path) -> None:
    """The false-positive direction, and the case this gate is most likely to hurt: a defect
    ticket that is **still open** has a probe that is supposed to be red.

    A gate that cannot tell the two apart stays lit for all work in progress, and a gate that is
    always lit is no gate.
    """
    r = _repo(tmp_path, [_bug("qs-aaa", status="open")])
    probe_path("qs-aaa", root=r).write_text(_CLAIM)

    assert audit_probes(root=r, allow=frozenset(), standing_red_allow={}) == []


def test_blocked_and_deferred_are_not_closed(tmp_path: Path) -> None:
    """``blocked`` / ``deferred`` / ``in_progress`` are all still work in progress -- only
    ``closed`` counts as a closed ticket."""
    r = _repo(
        tmp_path,
        [_bug("qs-b", status="blocked"), _bug("qs-d", status="deferred")],
    )
    for tid in ("qs-b", "qs-d"):
        probe_path(tid, root=r).write_text(_CLAIM)

    assert closed_bug_tickets(root=r) == []
    assert audit_probes(root=r, allow=frozenset(), standing_red_allow={}) == []


def test_the_standing_red_inventory_only_shrinks(tmp_path: Path) -> None:
    """Ratchet on the legacy exemptions: a ticket that is no longer red but stays in the
    inventory is reported by the gate itself.

    Same discipline as ``stale-allow`` / ``test_legacy_allowlist_only_shrinks`` /
    ``LEGACY_UNCHARGED_PODS`` -- a stale exemption is where the next omission hides.
    """
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    probe_path("qs-aaa", root=r).write_text(_HEALED_CLAIM)

    (gap,) = audit_probes(root=r, allow=frozenset(), standing_red_allow={"qs-aaa": "存量"})

    assert gap.kind == "stale-standing-red"


def test_a_reopened_ticket_leaves_the_inventory(tmp_path: Path) -> None:
    """After a reopen the forward gate takes over and the ticket should leave the inventory --
    otherwise one ticket hangs on both legs."""
    r = _repo(tmp_path, [_bug("qs-aaa", status="open")])
    probe_path("qs-aaa", root=r).write_text(_CLAIM)

    (gap,) = audit_probes(root=r, allow=frozenset(), standing_red_allow={"qs-aaa": "存量"})

    assert gap.kind == "stale-standing-red"


def test_the_reverse_gate_reads_the_committed_mirror_too(tmp_path: Path) -> None:
    """The reverse direction must also work with only the committed mirror -- cloud CI cannot
    install bd, and that is the one place nobody can bypass."""
    r = _repo(tmp_path, [_bug("qs-mirror-closed", status="closed")])

    assert closed_bug_tickets(root=r) == ["qs-mirror-closed"]


def test_a_stale_live_bd_is_reported_as_a_disagreement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stale **live bd** is another failure direction for this gate, and the worse one.

    Observed shape (qs-1kwa re-review): after a PR merges, bd says `qs-zadr` is still open while
    the committed mirror says closed. Because `bd` is the **preferred** source, the stale source
    beats the fresh one -- on the same clean tree, someone with a stale bd sees the gate red and
    CI (mirror only) sees it green. A stale mirror only makes the gate **blind** (misses but no
    false alarms); a stale live bd makes it **falsely red**.

    So "bd answered, but disagrees with the committed mirror" is itself a **reportable state**,
    not a reason to quietly trust bd.
    """
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    # bd is stuck in the past: it still thinks qs-aaa is open while the mirror already says closed.
    monkeypatch.setattr(
        probes_mod,
        "_bd_rows",
        lambda root, status: [{"id": "qs-aaa", "issue_type": "bug"}] if status == "open" else [],
    )

    disagreement = ticket_source_disagreement(root=r)

    assert disagreement, (
        "A stale bd disagrees with the mirror, but the disagreement was not reported"
    )
    assert any("qs-aaa" in ids for ids in disagreement.values())


def test_agreement_between_bd_and_the_mirror_is_silent_positive_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Positive control: **no report** when the two sources agree -- a disagreement detector that
    fires on everyone is ignored at once."""
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    monkeypatch.setattr(
        probes_mod,
        "_bd_rows",
        lambda root, status: [{"id": "qs-aaa", "issue_type": "bug"}] if status == "closed" else [],
    )

    assert ticket_source_disagreement(root=r) == {}


def test_without_bd_there_is_nothing_to_disagree_with_positive_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Positive control: the CI path (no bd) is always empty -- with only one source there is
    nothing to disagree about, so there should be no noise."""
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed")])
    monkeypatch.setattr(probes_mod, "_bd_rows", lambda root, status: None)

    assert ticket_source_disagreement(root=r) == {}
    assert ticket_source(root=r).kind == "mirror"


def test_the_failure_text_names_which_source_answered() -> None:
    """The failure text must carry the source -- otherwise a false red depends on someone
    wondering "is my bd stale?"."""
    text = _verdict("headline", ["qs-x: something"])

    assert "票据取数口" in text
    assert ticket_source().kind in text


def test_a_stale_mirror_cannot_make_the_two_legs_contradict(tmp_path: Path) -> None:
    """A stale mirror is this gate's own failure mode, so pin what it **can** and **cannot** cause.

    Both legs read from the **same fetch**, so one ticket cannot land in both the open and the
    closed set -- a stale mirror at worst makes the reverse direction **one beat late** (a
    just-closed ticket still shows open: misses but no false alarms), or gives one false red
    when a ticket has **just been reopened**. The cost of the latter is running
    ``scripts/refresh_ticket_mirror.sh`` once; in exchange the gate really works on cloud CI.
    This case pins the "never self-contradicts" half.
    """
    r = _repo(tmp_path, [_bug("qs-aaa", status="closed"), _bug("qs-bbb", status="open")])

    assert set(open_bug_tickets(root=r)).isdisjoint(closed_bug_tickets(root=r))


def test_the_shipped_standing_red_inventory_is_accurate() -> None:
    """The shipped legacy inventory: every entry must **still be** a closed ticket plus a probe
    that is still XFAIL.

    Same shape as ``test_the_shipped_allowlist_is_accurate``. The inventory is only worth
    anything if it tells the truth; one entry that cannot be defended turns the whole inventory
    into noise.
    """
    stale = [g.ticket for g in audit_probes(root=".") if g.kind == "stale-standing-red"]

    assert not stale, (
        f"These entries no longer hold; remove them from LEGACY_CLOSED_STILL_RED: {stale}"
    )


def test_no_closed_bug_ticket_hides_a_still_red_probe() -> None:
    """Real state of this repo: outside the inventory, no closed defect ticket has a probe that
    is still red.

    Pairs with the forward ``test_no_new_bug_ticket_escapes_the_gate``: debt is visible but
    cannot grow.
    """
    gaps = [str(g) for g in audit_probes(root=".") if g.kind == "closed-still-red"]

    assert not gaps, _verdict("Ticket closed but probe still XFAIL (ADR-0012 / qs-1kwa)", gaps)


def test_the_standing_red_inventory_names_a_reason_for_every_entry() -> None:
    """Every inventory entry must carry a classification written **after reading the closing
    reason**.

    qs-1kwa is explicit: the first thing to do on this ticket is not to write the gate but to
    read each closing reason and classify -- because today "red deliberately deferred" and
    "closed but not fixed" look identical in the repo. An entry with no reason is unclassified.
    """
    thin = [t for t, why in LEGACY_CLOSED_STILL_RED.items() if len(why.strip()) < 20]

    assert not thin, f"These entries have no readable classification reason: {thin}"


# --------------------------------------------------------------------------------------
# Silent probes: shapes that turn themselves into skipped (qs-e1nu.22)
#
# A strict xfail rules on "red" and "green (XPASS)", and **skipped is the one outcome it does not
# cover**. Again both sides: the gate must catch shapes that go mute, and let through code that
# handles Skipped correctly -- a test covering only one side cannot tell "can catch" from
# "bites everyone".
# --------------------------------------------------------------------------------------


def _probe_with(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "probe.py"
    p.write_text(body, encoding="utf-8")
    return p


def test_a_probe_that_swallows_baseexception_is_reported(tmp_path: Path) -> None:
    """A probe's verdict itself travels via ``BaseException``: ``Skipped`` and the ``Failed``
    from ``pytest.fail()`` are not subclasses of ``Exception``. Swallowing it = a positive
    control that cannot go red."""
    p = _probe_with(
        tmp_path,
        "def test_x_positive_control() -> None:\n    try:\n        assert False\n"
        "    except BaseException:\n        pass\n",
    )

    (why,) = probe_shape(p).silent_skips

    assert "BaseException" in why


def test_a_bare_except_is_reported_too(tmp_path: Path) -> None:
    """A bare ``except`` is the same thing as ``except BaseException``, just without the name."""
    p = _probe_with(
        tmp_path, "def test_x() -> None:\n    try:\n        pass\n    except:\n        pass\n"
    )

    assert probe_shape(p).silent_skips


def test_a_module_level_skip_is_reported(tmp_path: Path) -> None:
    """The harshest kind: the whole file vanishes at once while still being a perfectly shaped
    probe in the AST."""
    p = _probe_with(tmp_path, 'import pytest\n\npytest.skip("no data", allow_module_level=True)\n')

    (why,) = probe_shape(p).silent_skips

    assert "pytest.skip()" in why


def test_a_skipif_on_the_claim_is_reported(tmp_path: Path) -> None:
    """skip is settled before xfail -- on a machine where the condition is unmet the claim is
    never ruled on, and CI is often exactly that machine."""
    p = _probe_with(
        tmp_path,
        "import pytest\n\n"
        '@pytest.mark.skipif(True, reason="no key")\n'
        '@pytest.mark.xfail(strict=True, reason="qs-x")\n'
        "def test_x() -> None:\n    assert False\n",
    )

    (why,) = probe_shape(p).silent_skips

    assert "pytest.mark.skipif" in why


def test_an_importorskip_is_reported(tmp_path: Path) -> None:
    """ "Give up if it cannot be installed" is considerate for ordinary tests; for a probe it
    swaps the claim for a quiet green line."""
    p = _probe_with(
        tmp_path, 'import pytest\n\nnautilus = pytest.importorskip("nautilus_trader")\n'
    )

    assert probe_shape(p).silent_skips


def test_a_silent_skip_shape_reaches_the_ticket_level_audit(tmp_path: Path) -> None:
    """The shape criterion must really be wired into the gate -- a check that only fires in a
    unit test is not a gate."""
    r = _repo(tmp_path, [_bug("qs-aaa")])
    probe_path("qs-aaa", root=r).write_text(
        _CLAIM + '\ndef test_y() -> None:\n    pytest.skip("later")\n', encoding="utf-8"
    )

    kinds = {g.kind for g in audit_probes(root=r, allow=frozenset())}

    assert kinds == {"silent-skip"}


def test_translating_an_escaped_skip_into_a_failure_is_not_flagged(tmp_path: Path) -> None:
    """False-positive direction: the **correct** pattern set by qs-e1nu.19 -- translate an
    escaped ``Skipped`` into a failure in place.

    This is who the criterion is most likely to hurt: an author who handled Skipped carefully.
    His ``except pytest.skip.Exception`` names the exception it intends to catch, which is not
    the same as a blanket ``BaseException``.
    """
    p = _probe_with(
        tmp_path,
        "import pytest\n\n"
        "def test_x() -> None:\n"
        "    try:\n"
        "        with pytest.raises(ValueError):\n"
        "            boom()\n"
        "    except pytest.skip.Exception as exc:\n"
        '        pytest.fail(f"被吞成了 skip:{exc}")\n',
    )

    assert probe_shape(p).silent_skips == ()


def test_every_probe_in_the_repo_is_free_of_silent_skips() -> None:
    """Zero false positives across the board + real guards across the board: every probe file in
    the repo passes this criterion.

    Gating one notch wider than just open defect tickets is **deliberate** -- after a ticket
    closes the probe stays as a regression guard, and a muted regression guard is the same as
    no guard: nobody will notice.
    """
    probes = sorted((_REPO_ROOT / "tests" / "probes").glob("test_*.py"))
    assert len(probes) > 10, (
        "The probes directory is empty -- the assertion below would become vacuously true"
    )

    flagged = {p.name: probe_shape(p).silent_skips for p in probes if probe_shape(p).silent_skips}

    assert not flagged, f"These probes can turn themselves into a skip: {flagged}"


@pytest.mark.parametrize("ticket", ["qs-aaa", "qs-e1nu.19", "qs-x.1.2", "qs-a-b.c"])
def test_a_probe_filename_is_always_a_valid_module_name(ticket: str) -> None:
    """The file name is the module name: pytest feeds the basename to ``import_module``, and a
    dot is a package separator. A gate that demands a "file name pytest cannot load" can only
    be bypassed."""
    assert probe_path(ticket).stem.isidentifier(), probe_path(ticket).name


# --------------------------------------------------------------------------------------
# Outcome guard: the half the AST cannot see (tests/probes/conftest.py)
# --------------------------------------------------------------------------------------


class _FakeReport:
    """The smallest report body that :func:`pytest_runtest_makereport` can work with."""

    def __init__(self, outcome: str, *, wasxfail: str | None = None) -> None:
        self.nodeid = "tests/probes/test_qs_x.py::test_claim"
        self.outcome = outcome
        self.longrepr: object = ("f.py", 3, "Skipped: 没 key")
        if wasxfail is not None:
            self.wasxfail = wasxfail

    @property
    def skipped(self) -> bool:
        return self.outcome == "skipped"


def _drive_the_guard(report: _FakeReport) -> _FakeReport:
    """Drive that hook through pluggy's wrapper protocol -- tests the real hook, not a copy."""
    from tests.probes.conftest import pytest_runtest_makereport

    gen = pytest_runtest_makereport(item=None, call=None)  # type: ignore[arg-type]
    next(gen)
    try:
        gen.send(report)
    except StopIteration as stop:
        return stop.value  # type: ignore[no-any-return]
    raise AssertionError("The guard did not finish after one yield")


def test_the_runtime_guard_turns_a_skipped_probe_into_a_failure() -> None:
    """Observed trap from qs-e1nu.19: ``Skipped`` is raised by the callee and escapes the probe
    body through ``pytest.raises``. The AST cannot see it but the outcome can -- so intercept at
    the outcome level."""
    out = _drive_the_guard(_FakeReport("skipped"))

    assert out.outcome == "failed"
    assert "哑探针" in str(out.longrepr)


def test_the_runtime_guard_leaves_a_real_xfail_alone_positive_control() -> None:
    """The gate must be able to go green: pytest records an xfail with the same ``skipped``
    outcome, and that is exactly what a probe **working normally** looks like. A guard that
    cannot tell the two apart turns every red probe into a false red."""
    out = _drive_the_guard(_FakeReport("skipped", wasxfail="qs-x: the defect"))

    assert out.outcome == "skipped"


def test_the_runtime_guard_leaves_a_passing_probe_alone_positive_control() -> None:
    out = _drive_the_guard(_FakeReport("passed"))

    assert out.outcome == "passed"


def test_the_silent_skip_verdict_says_what_to_do_next() -> None:
    """A failure message that only says "not allowed" gets bypassed as noise -- it must carry
    the next step."""
    text = silent_skip_verdict("tests/probes/test_qs_x.py::test_claim", "Skipped: 没 key")

    assert "qs-e1nu.19" in text
    assert "pytest.fail" in text
    assert "tests/probes/test_qs_x.py::test_claim" in text


def test_the_legacy_backlog_is_fully_paid_off() -> None:
    """The legacy backlog is cleared -- **any** allowlist entry is now a regression that needs an
    explanation.

    This was originally written the other way round: "the allowlist must not be empty", guarding
    against someone emptying it as a "fix". It correctly fired once this round -- and this time
    the list is empty not through a bypass but because **every one** of the v0.8 review tickets
    really got an executable probe (qs-3dwd / qs-pj1g / qs-t435 / qs-un46 / qs-zzrq / qs-zadr /
    qs-q3dn / qs-g8ml / qs-pg3r / qs-sa5e, 10 of 11; qs-eqnr was fixed and closed).

    So the assertion flipped direction, and its **strength only grows**: from "don't pretend
    there is no backlog" to "the backlog is zero; if it reappears it must be explained". If an
    exemption ever really has to be added again, this goes red first, which is exactly the
    moment to state the reason.
    """
    assert not LEGACY_UNPROBED_BUGS, (
        f"The backlog was cleared on 2026-08-01; a new exemption needs a reason: {sorted(LEGACY_UNPROBED_BUGS)}"
    )
