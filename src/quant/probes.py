"""A defect claim must carry an executable falsification probe -- a repo-level mechanism (ADR-0012).

Of the 8 claims one architecture review produced, **3 were falsified and 2 were corrected** -- 62%
needed changing. Every falsified claim was one cheap falsification check away from being caught:
"the A-share universe has survivorship bias" only needed one known delisted stock to see what its
rows look like; "future is_st dates cause look-ahead" only needed a glance at whether the consumer
clips them. The failure mode is not judgment but **reporting before running that step**. Without
long-term memory it keeps recurring: the same "defect" is rediscovered and a ticket is filed
again, even though it was already resolved or ruled on elsewhere.

This module turns the ADR-0012 rule into something machine-checkable:

    A defect claim without an executable probe is a hypothesis, not a finding.

## What a probe looks like

``tests/probes/test_<ticket>.py``, containing both of these:

1. **The claim itself** -- at least one ``@pytest.mark.xfail(strict=True)`` test. While the defect
   exists it is red, and xfail records it as an "expected red"; when the defect is fixed it turns
   green, and ``strict=True`` makes the **unexpected pass itself a failure**, forcing you to come
   back, remove the marker and close the ticket. **A probe is therefore the claim, the acceptance
   criterion and a permanent regression guard at once.**
2. **A positive control** -- an ordinary test whose function name contains ``positive_control``,
   proving that the probe's **detector actually fires**. Without it a probe may be measuring
   something else: the qs-ge8a one used ``max(date)`` to measure an archive padded to the full
   calendar, so it **never had the ability to answer correctly**, yet it looked perfectly normal.

## Why strict xfail is the right primitive

It makes three things hold at once, without anyone having to remember to do them: CI is green
when the ticket is filed (the claim is recorded and executable), CI goes red when the defect is
fixed (forced wrap-up), and a fabricated defect XPASSes immediately (if you cannot write a red
probe, you have not shown the defect exists).

## The reverse direction: ticket closed, probe still red

The same loop has two legs. The one above guards "a ticket must carry a probe"; the other guards
**closing the ticket**: a ``closed`` defect ticket's probe may not still be a red
``xfail(strict=True)``. The cost of missing this leg was measured -- ``qs-zadr`` was closed on the
strength of a commit sitting on an **unmerged branch**, the probe stayed red, and a strict xfail
**passes while the defect still exists**, so CI was all green and the contradiction sat there for
7 days unnoticed (qs-1kwa).

An exception must be **named**, not remembered: write :data:`STANDING_RED_MARKER` in the xfail's
``reason``, followed by the tracking ticket id. A "deliberately kept red" then becomes a greppable,
auditable declaration, instead of a silence that looks exactly like "closed but not fixed".

## Boundary (deliberately not done)

Refactors are not covered. The executable form of "behaviour unchanged" is a characterization
test, which has a different shape, and **you cannot reliably tell from a diff whether a change is
a refactor** -- forcing it would build a gate that is either non-executable or always red. A gate
that is always lit for all work in flight is no gate (this lesson was already paid for in the
qs-pfpf allowlist design).
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

#: Where probes live. One file per ticket, easy to grep and to delete with the ticket.
PROBE_DIR = Path("tests/probes")
#: How a positive control is recognised: the function name contains this word. Convention over
#: configuration -- nobody uses a convention that needs a registry.
POSITIVE_CONTROL_MARKER = "positive_control"

#: The file name is the module name, and a module name must be a legal identifier -- see :func:`probe_path`.
_IDENTIFIER_UNSAFE = re.compile(r"[^0-9A-Za-z_]")

#: Things a probe file may not call. A probe that decides at runtime "I cannot run today" is a
#: permanent exemption nobody had to sign off -- the green it reports looks exactly like
#: "checked, no problem" on CI.
_FORBIDDEN_CALLS: frozenset[str] = frozenset(
    {"pytest.skip", "pytest.importorskip", "pytest.skip.Exception"}
)
#: The marker form of the same discipline. skip is resolved before xfail -- a skipif pressed on the
#: claim means the claim is **never adjudicated at all**.
_FORBIDDEN_MARKS: frozenset[str] = frozenset({"pytest.mark.skip", "pytest.mark.skipif"})

#: Defect tickets that already existed when this mechanism landed (2026-08-01) and had no probe
#: yet. **It can only get shorter**: a ticket that already has a probe and stays here is reported by
#: :func:`audit_probes` itself -- a stale exemption is exactly where the next omission hides. There
#: were 11 on the day it landed; the same round cleared it by adding a probe for every v0.8 review
#: finding. **Keep this constant**: the next bulk migration (say, requiring probes for
#: task/feature too) needs the same shape, and reinventing a shrink-only allowlist is more
#: error-prone than keeping an empty one.
LEGACY_UNPROBED_BUGS: frozenset[str] = frozenset()

#: A named declaration that "this red is deliberate" -- written in the xfail's ``reason``, followed
#: by the tracking ticket id. Example: ``@pytest.mark.xfail(strict=True, reason="STANDING-RED
#: qs-xxxx: kept as the forcing wrap-up of the pod migration")``. Without it, "deliberately
#: deferred red" and "closed but not fixed" look **exactly alike** in the repo and nobody can tell
#: them apart at a glance -- which is precisely what qs-1kwa set out to eliminate. The declaration
#: is **greppable**: ``rg "STANDING-RED" tests/probes``.
STANDING_RED_MARKER = "STANDING-RED"

#: The reverse-direction backlog (qs-1kwa): tickets that are **already closed** while their probe
#: is still XFAIL and has no :data:`STANDING_RED_MARKER` declaration. The value is the
#: classification obtained by reading each closing reason, written here so that "how many are
#: really falsely closed" is a number that **can be said out loud** -- the first step qs-1kwa asked for.
#:
#: **This roster already shrank once on its first day, which is worth recording.** Counted on
#: `059f2038` it was **9 tickets / 13 claims** (qs-3dwdx2 / qs-g8ml / qs-pg3r / qs-pj1g / qs-q3dn /
#: qs-sa5e / qs-shajx3 / qs-t435x2 / qs-zzrq) -- matching, entry by entry, the table qs-1kwa's
#: ticket text measured independently. PR #629 ("turn six v0.8 review findings from red probes
#: into green ones") then really fixed eight of them and removed the markers; the ratchet reported
#: them as ``stale-standing-red`` on the spot, and the roster shrank to the single entry below.
#: **State a number together with the tree it belongs to**, otherwise "9" and "1" look like a
#: contradiction when they are two different measurements.
#:
#: Same discipline as :data:`LEGACY_UNPROBED_BUGS`: **it can only get shorter**. A ticket that no
#: longer XFAILs but stays here is reported by :func:`audit_probes` as ``stale-standing-red``. The
#: correct way to clear an entry is one of two: fix the defect (probe XPASSes => remove the xfail
#: marker => delete it here), or **reopen** the ticket (once reopened the forward-direction gate
#: takes over and it should no longer be here). Relabelling a false closure as ``STANDING-RED`` to
#: silence the red is **not allowed**: STANDING-RED means "this red is a forcing function by
#: design", not "I do not want CI to be red".
LEGACY_CLOSED_STILL_RED: dict[str, str] = {
    "qs-shaj": (
        'The ticket\'s notes say outright "PR #638 is not merged, do not close the ticket", yet it is '
        "closed; the three pod re-slicing geometry claims are still red. The qs-1kwa ticket guesses it "
        'is "deliberately kept as the forcing wrap-up of the pod migration" -- **not verified**, and '
        'that is exactly why this gate exists: today there is no telling "deliberately deferred red" '
        'from "closed but not fixed". To clear it, first answer that question, then pick one: '
        "reopen the ticket, or name STANDING-RED in the probe."
    ),
}


@dataclass(frozen=True, slots=True)
class ProbeGap:
    """The gap between a defect claim and its probe."""

    ticket: str
    kind: str
    detail: str

    def __str__(self) -> str:
        return f"{self.ticket}: {self.detail}"


def probe_path(ticket: str, *, root: Path | str = ".") -> Path:
    """Ticket id -> its probe file.

    **The file name is the module name.** pytest's default import mode takes the basename to
    ``import_module``, so the stem must be a legal Python identifier: a dot in a module name is a
    package separator, not a character, so ``test_qs_e1nu.19`` would be read as "module ``19``
    under package ``test_qs_e1nu``", and ``ModuleNotFoundError`` was observed. So every
    character outside identifier characters is normalised to ``_``, not just hyphens (qs-e1nu.22).

    This matches the hand-written precedent -- the ``qs-e1nu.19`` probe has been called
    ``test_qs_e1nu_19.py`` since day one. The direction is **to make the code catch up with the
    precedent**: the reverse (accepting dotted file names) would make the gate demand a file pytest
    cannot load, and the only way out would then be to bypass the gate.

    Normalisation is **many-to-one**: ``qs-x.1`` and ``qs-x-1`` land on the same file. bd's
    sub-ticket numbering (``.n``) and hyphens in slugs do not actually collide; if they ever did,
    the two tickets would share one probe -- recorded here as a known boundary, not worth adding a
    registry for.
    """
    return Path(root) / PROBE_DIR / f"test_{_IDENTIFIER_UNSAFE.sub('_', ticket)}.py"


@dataclass(frozen=True, slots=True)
class TicketSource:
    """Which data source answered this batch of tickets, and how old it is -- the failure message of this gate must say both.

    Measured lesson (qs-1kwa re-review): ``bd`` is the **preferred** source, and the bd database on
    a dev machine may be stuck at the moment the session started; after a PR merges, bd says a
    ticket is still open while the committed mirror says closed. So on the same clean tree, someone
    with a stale bd sees the gate red while CI (mirror only) sees it green -- and **not one
    sentence** of the failure message lets them tell that "the red is in the ticket data, not the
    code". The two directions fail differently, and both must be stated:

    * stale mirror => the gate **goes blind** (a just-closed ticket still shows open, so the
      reverse leg rings one beat late);
    * stale live bd => the gate **falsely goes red**, and because bd is preferred, **the stale
      source beats the fresh one**. This is the worse direction: red all over a clean tree, for a
      reason that is not in the tree.
    """

    kind: str  # "bd" | "mirror"
    detail: str

    def __str__(self) -> str:
        return f"{self.kind}({self.detail})"


def _mirror_path(root: Path | str) -> Path:
    return Path(root) / "research" / "backlog" / "tickets.jsonl"


def _mirror_age(root: Path | str) -> str:
    p = _mirror_path(root)
    if not p.is_file():
        return "missing"
    stamp = datetime.fromtimestamp(p.stat().st_mtime, tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
    return f"mtime {stamp}"


def ticket_source(*, root: Path | str = ".") -> TicketSource:
    """Which source this fetch will use -- for failure messages to cite; the same selection logic as :func:`_bug_tickets`."""
    if shutil.which("bd") and _bd_rows(root, "open") is not None:
        return TicketSource(
            "bd",
            "live, the local bd database; if it is stuck in the past this gate will falsely go red",
        )
    return TicketSource("mirror", _mirror_age(root))


def _bd_rows(root: Path | str, status: str) -> list[dict[str, object]] | None:
    """``bd list --status <status> --json``; returns ``None`` when it cannot answer (not an empty list).

    An empty list and "cannot answer" must stay separate: the former is a fact, the latter is the
    absence of one -- treating the latter as the former turns the gate into "no opinion".
    """
    if not shutil.which("bd"):
        return None
    try:
        out = subprocess.run(
            ["bd", "list", "--status", status, "--json"],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
            cwd=str(root),
        ).stdout
        rows = json.loads(out)
    except (subprocess.SubprocessError, ValueError, OSError):
        return None  # bd is present but cannot answer -> use the mirror, instead of making the gate "no opinion"
    return rows if isinstance(rows, list) else None


def _mirror_rows(root: Path | str, status: str) -> list[str]:
    mirror = _mirror_path(root)
    if not mirror.is_file():
        return []
    out_ids: list[str] = []
    for line in mirror.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if str(r.get("issue_type", "")).lower() == "bug" and str(r.get("status", "")) == status:
            out_ids.append(str(r["id"]))
    return sorted(out_ids)


def ticket_source_disagreement(*, root: Path | str = ".") -> dict[str, list[str]]:
    """Where ``bd`` and the committed mirror disagree on "which defect tickets are open / closed" -- empty dict = they agree.

    **The disagreement is itself a reportable state**, not something to quietly paper over by
    letting bd override the mirror. When a dev machine's bd is stuck in the past, this function is
    the **one-sentence answer** to "is the red in the ticket data or in the code". Without bd (CI)
    it is always empty: only one source is left, so there is nothing to disagree.
    """
    out: dict[str, list[str]] = {}
    for status in ("open", "closed"):
        rows = _bd_rows(root, status)
        if rows is None:
            return {}
        live = sorted(str(r["id"]) for r in rows if str(r.get("issue_type", "")).lower() == "bug")
        mirror = _mirror_rows(root, status)
        only_bd = sorted(set(live) - set(mirror))
        only_mirror = sorted(set(mirror) - set(live))
        if only_bd:
            out[f"{status}: only bd says so"] = only_bd
        if only_mirror:
            out[f"{status}: only the mirror says so"] = only_mirror
    return out


def _bug_tickets(root: Path | str, status: str) -> list[str]:
    """Defect tickets in a given status -- read live if ``bd`` exists, otherwise fall back to the committed mirror.

    Same fetch strategy as the docs-site board (``mkdocs_hooks/live_research.py``): a ticket filed
    on a dev machine takes effect immediately, and cloud CI can run with only the mirror. A lagging
    mirror means a new ticket is gated one refresh cycle later, a **deliberate** trade-off -- the
    alternative is CI depending on a binary it cannot install.

    **Is the mirror good enough as the criterion for the reverse direction (``closed``)? An honest
    answer.** Yes, but the two directions fail differently and must be stated separately:

    * ``open`` direction: a lagging mirror = **a missed gate** (a newly filed ticket is not in the
      mirror yet). Local pre-push reads live bd and is the earliest interception point; CI is just
      the backstop.
    * ``closed`` direction: a lagging mirror comes in two kinds: a just-closed ticket still shows
      open in the mirror => the reverse gate **rings one beat late** (misses but never misfires,
      safe); whereas a **just-reopened** ticket still shows closed in the mirror => the reverse
      gate gives a **false red**. The latter is the only source of false red on this leg, and the
      cost is running ``scripts/refresh_ticket_mirror.sh`` once. It is accepted because reopening a
      defect ticket is far rarer than filing a new one, and in exchange the gate really works in
      the **one place nobody can bypass** (cloud CI) -- the qs-zadr mis-closure lay there for 7 days
      precisely because nobody could see it, locally or in CI.
    """
    rows = _bd_rows(root, status)
    if rows is not None:
        return sorted(str(r["id"]) for r in rows if str(r.get("issue_type", "")).lower() == "bug")
    return _mirror_rows(root, status)


def open_bug_tickets(*, root: Path | str = ".") -> list[str]:
    """Open defect tickets -- the input of the forward-direction gate (filing a ticket requires a probe)."""
    return _bug_tickets(root, "open")


def closed_bug_tickets(*, root: Path | str = ".") -> list[str]:
    """Closed defect tickets -- the input of the reverse-direction gate (a probe may not still be red once the ticket is closed, qs-1kwa).

    Only ``closed`` counts. ``blocked`` / ``deferred`` / ``in_progress`` are all still work in
    progress, and their probes **should** be red -- counting them would keep this gate lit for all
    work in flight, and a gate that is always lit is no gate.
    """
    return _bug_tickets(root, "closed")


@dataclass(frozen=True, slots=True)
class ProbeShape:
    """The static shape of a probe file -- three orthogonal questions.

    ``has_claim`` / ``has_control``: does it assert anything? does its detector actually fire?
    ``silent_skips``: can it go mute? Each entry is a plain sentence saying why that line silences the probe.
    ``undeclared_claims``: which strict-xfail claims do **not** name :data:`STANDING_RED_MARKER`.
    While the ticket is open this is the norm (red should be red); once the ticket is closed it is
    the contradiction qs-1kwa is after.
    """

    has_claim: bool
    has_control: bool
    silent_skips: tuple[str, ...] = ()
    undeclared_claims: tuple[str, ...] = ()


def _caught_names(handler: ast.ExceptHandler) -> list[str]:
    if handler.type is None:
        return ["<bare except>"]
    items = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return [ast.unparse(i) for i in items]


def _swallows_the_verdict(caught: str) -> bool:
    """Whether this ``except`` would also swallow the probe's own verdict."""
    return caught == "<bare except>" or caught.rsplit(".", 1)[-1] == "BaseException"


def probe_shape(path: Path) -> ProbeShape:
    """Read a probe file and answer those three questions. Uses the AST, not regexes -- several files
    in this repo mention ``xfail`` in comments, and a regex would misjudge them as having probes.

    **Where the ``silent_skips`` criterion comes from.** ``xfail(strict=True)`` adjudicates only two
    outcomes: red (absorbed) and green (XPASS, forcing you back to wrap up). ``skipped`` is the
    **one outcome it does not cover** -- a probe that turns itself into a skip is always a quiet
    green line on CI, looking exactly like "checked, no problem". So the criterion does not catch
    "is there a skip in the file", but two things: **can the outcome become skipped**, and **can
    the probe's verdict be swallowed**. Accordingly, three rules:

    * ``except BaseException`` / bare ``except`` -- the probe's verdict itself travels through
      ``BaseException``: neither ``Skipped`` nor the ``Failed`` raised by ``pytest.fail()`` is a
      subclass of ``Exception``. Swallowing it either creates a **positive control that cannot go
      red** (the qs-ge8a failure mode: the detector never had the ability to answer correctly), or
      eats the step someone else wrote to "translate an escaped skip into a failure on the spot"
      (the qs-e1nu.19 pattern). To catch, name the exception you mean -- nobody has ever really
      wanted to catch ``BaseException``.
    * ``pytest.skip()`` / ``pytest.importorskip()`` / ``raise pytest.skip.Exception`` ——
      every entry point by which a skip can start from the **probe file itself**. The module-level
      one is the harshest: the whole file vanishes at once, claim and control together, while on
      the AST it still looks like a perfectly shaped probe. If it cannot run, make it **red**, not skip.
    * ``pytest.mark.skip`` / ``skipif`` -- skip is resolved before xfail, so on a machine where the
      condition is not met the claim is **never adjudicated at all**, and CI is very often that machine.

    **What it cannot catch** (written down here because a gate that believes it covers everything
    is more dangerous than no gate): a ``Skipped`` raised by the **production code** being called,
    which escapes the probe body through ``pytest.raises`` (it only catches ``Exception``) --
    qs-e1nu.19 measured exactly this one, and it is statically invisible. That half is covered by
    the outcome guard in ``tests/probes/conftest.py`` (:func:`silent_skip_verdict`). Together they
    amount to "mute probes get caught": **shapes writable in the file belong to the AST; what only
    becomes known by running belongs to the outcome.**
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return ProbeShape(False, False, ())
    has_claim = has_control = False
    silent: list[tuple[int, str]] = []
    undeclared: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            for caught in _caught_names(node):
                if _swallows_the_verdict(caught):
                    silent.append(
                        (
                            node.lineno,
                            f"L{node.lineno} catches {caught}: Skipped and the Failed from pytest.fail() both "
                            "inherit BaseException -- swallowing it swallows the probe's own verdict; "
                            "name the exception you mean to catch",
                        )
                    )
        elif isinstance(node, ast.Call) and ast.unparse(node.func) in _FORBIDDEN_CALLS:
            called = ast.unparse(node.func)
            silent.append(
                (
                    node.lineno,
                    f'L{node.lineno} calls {called}(): a probe that can decide "I cannot run today" = '
                    "a permanent exemption nobody had to sign off; if it cannot run make it red, not skip",
                )
            )
        elif isinstance(node, ast.Attribute) and ast.unparse(node) in _FORBIDDEN_MARKS:
            silent.append(
                (
                    node.lineno,
                    f"L{node.lineno} {ast.unparse(node)}: skip is resolved before xfail -- on a machine "
                    "where the condition is not met the claim is never adjudicated, and CI is often that machine",
                )
            )
        elif isinstance(node, ast.FunctionDef):
            if POSITIVE_CONTROL_MARKER in node.name:
                has_control = True
            for dec in node.decorator_list:
                call = dec if isinstance(dec, ast.Call) else None
                target = call.func if call else dec
                if "xfail" not in ast.unparse(target):
                    continue
                strict = any(
                    kw.arg == "strict" and getattr(kw.value, "value", None) is True
                    for kw in (call.keywords if call else [])
                )
                if not strict:
                    continue
                has_claim = True
                reason = next(
                    (
                        kw.value.value
                        for kw in (call.keywords if call else [])
                        if kw.arg == "reason"
                        and isinstance(kw.value, ast.Constant)
                        and isinstance(kw.value.value, str)
                    ),
                    "",
                )
                if STANDING_RED_MARKER not in reason:
                    undeclared.append(node.name)
    return ProbeShape(
        has_claim,
        has_control,
        tuple(msg for _, msg in sorted(silent)),
        tuple(sorted(set(undeclared))),
    )


def silent_skip_verdict(nodeid: str, detail: str) -> str:
    """What to say when a probe reports itself as ``skipped`` -- used by ``tests/probes/conftest.py``.

    This is the half that :func:`probe_shape` cannot catch: a ``Skipped`` raised by the production
    code being called escapes the probe body through ``pytest.raises`` (which only catches
    ``Exception``). Statically invisible, visible in the outcome -- so intercept at the outcome
    level: a probe's outcome may only be passed / failed / xfailed.
    """
    return (
        f"探针把自己报成了 skipped:{nodeid}\n"
        f"  原因:{detail}\n"
        "  一条会变 skip 的探针是哑探针(ADR-0012 / qs-e1nu.22):strict xfail 裁决红与绿,\n"
        "  skipped 是它唯一不管的那一种,于是这条主张从此永远是一行安静的绿。\n"
        "  Skipped 继承 BaseException,pytest.raises 拦不住 —— 若它是被调用方抛出来的,\n"
        "  照 qs-e1nu.19 的写法就地翻译:\n"
        "      try:\n"
        "          with pytest.raises(TheError):\n"
        "              call()\n"
        "      except pytest.skip.Exception as exc:\n"
        "          pytest.fail(f'...被吞成了 skip:{exc}')\n"
        "  若是环境真的供给不上,那这条主张就还不是可执行证据 —— 改成注入/mock,不要 skip。"
    )


def audit_probes(
    *,
    root: Path | str = ".",
    allow: frozenset[str] | None = None,
    standing_red_allow: dict[str, str] | None = None,
) -> list[ProbeGap]:
    """Every gap between defect tickets and probes -- **both** directions of the loop.

    Seven kinds are reported, not just "missing file" -- a probe that exists but has the wrong
    shape is more dangerous than no probe, because it looks as if it already guards the claim:

    * ``missing``      -- an open defect ticket has no probe file;
    * ``no-claim``     -- the probe exists but has no ``xfail(strict=True)`` claim (it asserts nothing);
    * ``no-control``   -- the probe exists but has no positive control (it may be measuring
      something else -- the qs-ge8a lesson);
    * ``silent-skip``  -- the probe exists with the full shape, but it can turn itself into
      ``skipped``, and strict xfail does not count skip as red (qs-e1nu.22; see
      :func:`probe_shape` for the criterion and its boundary);
    * ``stale-allow``  -- a ticket in the allowlist already has a probe; remove it from the allowlist.

    The reverse direction (qs-1kwa) adds two more kinds:

    * ``closed-still-red``    -- the ticket is ``closed`` while its probe still has an
      ``xfail(strict=True)`` claim that does not declare :data:`STANDING_RED_MARKER`. A strict xfail
      **passes** while the defect still exists, so this contradiction never rings by itself --
      unless someone asks. This is how qs-zadr lay there for 7 days;
    * ``stale-standing-red``  -- a ticket in :data:`LEGACY_CLOSED_STILL_RED` is no longer red;
      delete the entry. Same ratchet as ``stale-allow``: the allowlist may only shrink.

    **Deliberately not reported**: "a ticket in the allowlist is no longer in the open defect
    set". It looks like a natural extension of the same discipline, but it rests the criterion on
    **absence**, and absence is not evidence here: cloud CI reads a lagging mirror, in which a
    still-open ticket may not be found -- so the gate would give a whole batch of false reds in the
    one place nobody can bypass. ``stale-allow`` rests only on the positive fact that **the probe
    file exists**, which holds under both ways of fetching.
    """
    allowed = LEGACY_UNPROBED_BUGS if allow is None else allow
    standing = LEGACY_CLOSED_STILL_RED if standing_red_allow is None else standing_red_allow
    gaps: list[ProbeGap] = []
    for ticket in open_bug_tickets(root=root):
        p = probe_path(ticket, root=root)
        if ticket in allowed:
            if p.is_file():
                gaps.append(
                    ProbeGap(
                        ticket,
                        "stale-allow",
                        f"already has probe {p} -- remove from LEGACY_UNPROBED_BUGS",
                    )
                )
            continue
        if not p.is_file():
            gaps.append(
                ProbeGap(
                    ticket,
                    "missing",
                    f"defect ticket has no probe: write {p} first, make it red, then file the ticket (ADR-0012)",
                )
            )
            continue
        shape = probe_shape(p)
        has_claim, has_control = shape.has_claim, shape.has_control
        for why in shape.silent_skips:
            gaps.append(
                ProbeGap(ticket, "silent-skip", f"{p} can turn itself into a skip -- {why}")
            )
        if not has_claim:
            gaps.append(
                ProbeGap(
                    ticket, "no-claim", f"{p} has no xfail(strict=True) claim -- it asserts nothing"
                )
            )
        if not has_control:
            gaps.append(
                ProbeGap(
                    ticket,
                    "no-control",
                    f"{p} has no positive control (no function name contains {POSITIVE_CONTROL_MARKER!r}): "
                    "a probe that cannot detect a known defect may have been measuring something else all along",
                )
            )
    gaps.extend(_closed_still_red_gaps(root=root, standing=standing))
    return gaps


def _closed_still_red_gaps(*, root: Path | str, standing: dict[str, str]) -> list[ProbeGap]:
    """Reverse direction: a probe may not still be red once its defect ticket is closed (qs-1kwa).

    The criterion is **static**, and that is why it works: the presence of ``xfail(strict=True)``
    is itself contradictory evidence. If the defect were fixed, XPASS would have forced the marker
    off long ago (failing to remove it = red CI); if the marker is still there, it can only mean
    "the defect is still there and the ticket is closed". So there is no need to run the probe to
    see whether it is red or green -- the half that is only known by running is not needed here.

    Both ``stale-standing-red`` kinds speak **only when the tree really contains that probe
    file**. Same discipline as ``stale-allow``: the criterion rests on the positive fact that
    **the probe file exists**, not on absence -- a tree without that probe (a test fixture, a
    partial checkout) has no evidence about this exemption and should have no opinion.
    """
    gaps: list[ProbeGap] = []
    closed = set(closed_bug_tickets(root=root))
    for ticket in sorted(closed):
        if ticket in standing:
            continue  # a named standing entry; handled by the ratchet below
        p = probe_path(ticket, root=root)
        if not p.is_file():
            continue  # deleting the probe after closing the ticket is a legitimate wrap-up, not a gap
        undeclared = probe_shape(p).undeclared_claims
        if undeclared:
            gaps.append(
                ProbeGap(
                    ticket,
                    "closed-still-red",
                    f"ticket is closed but {p} is still XFAIL: {', '.join(undeclared)} -- "
                    f"either the defect is not fixed (reopen the ticket), or this red is deliberate "
                    f"(name {STANDING_RED_MARKER} + the tracking ticket in the xfail reason)",
                )
            )
    for ticket in sorted(standing):
        p = probe_path(ticket, root=root)
        if not p.is_file():
            continue
        if ticket not in closed:
            gaps.append(
                ProbeGap(
                    ticket,
                    "stale-standing-red",
                    "this ticket is no longer in the closed set (reopened / status changed) -- the "
                    "forward-direction gate has taken over; delete the entry from LEGACY_CLOSED_STILL_RED",
                )
            )
        elif not probe_shape(p).undeclared_claims:
            gaps.append(
                ProbeGap(
                    ticket,
                    "stale-standing-red",
                    f"{p} is no longer red -- delete the entry from LEGACY_CLOSED_STILL_RED",
                )
            )
    return gaps


def main() -> int:
    """``python -m quant.probes`` -- exits 1 when a defect exists. The gate itself is also a probe."""
    root = os.environ.get("QUANT_REPO_ROOT", ".")
    gaps = audit_probes(root=root)
    src = ticket_source(root=root)
    print(f"ticket source: {src}")
    for why, ids in ticket_source_disagreement(root=root).items():
        print(f"WARN [ticket-source-disagreement] {why}: {', '.join(ids)}")
    if not gaps:
        print(
            f"ok — every open bug ticket carries a probe "
            f"({len(LEGACY_UNPROBED_BUGS)} on the legacy allowlist); "
            f"no closed bug ticket hides a still-red probe "
            f"({len(LEGACY_CLOSED_STILL_RED)} on the standing-red inventory)"
        )
        return 0
    for g in gaps:
        print(f"FAIL [{g.kind}] {g}")
    return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
