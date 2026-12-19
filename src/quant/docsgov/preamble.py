"""preamble — hard gate for changelog preamble integrity + docs conflict markers + skip-ci leakage (qs-4dk).

Background: in the v0.4 review wave, the cherry-pick tool the Cursor fleet used to rebuild review
branches repeatedly swallowed the preamble of ``docs/changelog.md`` (the title line / the
maintenance-convention block), or duplicated the title into two copies; once, ``=======``
conflict markers even landed in main, undetected because ``mkdocs --strict`` does not check
plain-text content. Both are **structural** problems (not whether a given changelog entry is
right), so a separate layer sits alongside ``docsgov.changelog`` (per-entry PR link/bullet
validation) and checks the file's own skeleton:

- ``check_changelog_preamble``: ``docs/changelog.md`` must start with ``# 更新日志 (Changelog)``
  (and it may appear only once -- guards against a duplicated title), and the maintenance-convention
  paragraph between the title and the first log entry must still be there (the keyword
  "维护约定" is used as an existence proxy rather than a verbatim match of the whole paragraph,
  allowing small wording edits).
- ``check_no_conflict_markers``: no file under ``docs/**`` may contain unresolved git conflict
  markers (``<<<<<<<`` / a line that is exactly ``=======`` / ``>>>>>>>``).
- ``check_no_skip_ci_directives`` (same root-cause family, qs-cdk7 item 1 folded in here to save
  a ticket): when the Cursor fleet iterates it adds ``[skip ci]`` to intermediate commit titles to
  save CI minutes; if a squash merge does not manually override the body, GitHub by default
  concatenates every squashed commit's message -- so ``[skip ci]`` lands **verbatim** in the
  message of that merge commit on main and **silently suppresses the CI that the main push should
  have run** (at least 7 merges were hit, with the full set of gates only run locally after the
  fact). It checks every commit message on the current branch (``origin/main..HEAD``) and FAILs
  if any contains a skip directive GitHub recognises (``[skip ci]`` / ``[ci skip]`` /
  ``[skip actions]`` / ``[actions skip]`` / ``[no ci]``, case-insensitive) -- as a reminder that
  ``gh pr merge --squash`` must explicitly pass ``--subject``/``--body`` to override, rather than
  letting the default-concatenated body carry the directive into main. **Known limitation**: if
  the HEAD commit of the last push itself carries a skip directive, GitHub will not even run this
  PR's CI, so this gate is suppressed along with it -- a self-referential blind spot of the
  suppression mechanism itself, which this gate cannot cover; the common scenario (only
  intermediate commits carry the directive, the final push that triggers the merge check does
  not) is still caught.

Mechanism: pure text matching + disk / ``git log`` reads, importing no non-docsgov quant.* module
(docsgov coupling discipline, ``tests/docsgov/test_docsgov_module.py``).
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from quant.docsgov.refs import Finding

CHANGELOG_PATH = "docs/changelog.md"
REQUIRED_TITLE = "# 更新日志 (Changelog)"
PREAMBLE_MARKER = "维护约定"

_CONFLICT_START = "<<<<<<<"
_CONFLICT_MID = "======="
_CONFLICT_END = ">>>>>>>"

#: GitHub's own recognized skip-CI directives (case-insensitive), see
#: https://docs.github.com/actions/managing-workflow-runs/skipping-workflow-runs —
#: any one of these anywhere in a commit message suppresses push/pull_request workflow
#: runs entirely for that commit, which is exactly the danger when it leaks into a
#: squash-merge commit that lands on main.
_SKIP_CI_DIRECTIVES = (
    "[skip ci]",
    "[ci skip]",
    "[skip actions]",
    "[actions skip]",
    "[no ci]",
)


def check_changelog_preamble(text: str, *, doc: str = CHANGELOG_PATH) -> list[Finding]:
    """``docs/changelog.md`` must open with the title and keep its maintenance-convention block.

    ``text`` is the full current file content (not a diff) — a bad cherry-pick that eats the
    header shows up as *removed* lines, which a diff-only check would miss; reading the actual
    file state is what catches it. Note: since qs-t2s2, ``docs/changelog.md`` is a compiled
    artifact (fragments live in ``changelog.d/``, see :mod:`quant.docsgov.changelog`), so this
    check runs against the compiled file's on-disk state either way — same call site, same
    reasoning, the fragment/compile split doesn't change this gate at all.
    """
    findings: list[Finding] = []
    lines = text.splitlines()
    first_nonblank = next((line for line in lines if line.strip()), "")

    if first_nonblank.strip() != REQUIRED_TITLE:
        findings.append(
            Finding(
                doc,
                "changelog-preamble-missing",
                doc,
                f"{doc} must start with {REQUIRED_TITLE!r} (found: {first_nonblank!r}) — "
                "a cherry-pick/rebase likely dropped or reordered the header.",
            )
        )

    title_count = sum(1 for line in lines if line.strip() == REQUIRED_TITLE)
    if title_count > 1:
        findings.append(
            Finding(
                doc,
                "changelog-preamble-duplicated",
                doc,
                f"{doc} has the title {REQUIRED_TITLE!r} {title_count} times — "
                "a rebuild tool likely duplicated the header instead of merging cleanly.",
            )
        )

    # The maintenance-convention block sits between the title and the first entry
    # (`## ...` heading). Scan only that span so a marker mentioned later (e.g. inside
    # an entry describing this very gate) can't paper over a genuinely missing preamble.
    first_entry_idx = next(
        (i for i, line in enumerate(lines) if line.startswith("## ")), len(lines)
    )
    head = "\n".join(lines[:first_entry_idx])
    if PREAMBLE_MARKER not in head:
        findings.append(
            Finding(
                doc,
                "changelog-preamble-missing",
                doc,
                f"{doc}'s maintenance-convention block (containing {PREAMBLE_MARKER!r}) is "
                "missing before the first entry — a cherry-pick/rebase likely dropped it.",
            )
        )

    return findings


def check_no_conflict_markers(root: Path, config: dict[str, Any] | None = None) -> list[Finding]:
    """No file under ``docs/**`` may contain an unresolved git conflict marker."""
    del config  # unused; signature mirrors other check_* entries for __main__ wiring symmetry
    findings: list[Finding] = []
    docs_dir = root / "docs"
    if not docs_dir.is_dir():
        return findings

    for path in sorted(docs_dir.rglob("*")):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary / unreadable — not a text merge-marker candidate
        rel = path.relative_to(root).as_posix()
        for lineno, line in enumerate(text.splitlines(), start=1):
            stripped = line.rstrip("\n")
            if (
                stripped.startswith(_CONFLICT_START)
                or stripped == _CONFLICT_MID
                or stripped.startswith(_CONFLICT_END)
            ):
                findings.append(
                    Finding(
                        rel,
                        "conflict-marker",
                        rel,
                        f"{rel}:{lineno}: unresolved merge-conflict marker ({stripped[:40]!r}) — "
                        "a conflicted merge/rebase landed on main undetected.",
                    )
                )
    return findings


def commit_messages(base: str, *, cwd: Path | None = None) -> list[str]:
    """One entry per commit in ``base..HEAD`` (full subject+body, ``git log %B``).

    Degrades to ``[]`` on any git failure (shallow checkout missing ``base``, detached
    HEAD with no such ref, etc.) — same graceful-empty policy as
    :func:`quant.docsgov.changelog.added_fragment_lines`; a check that can't get the
    diff must not crash ``docsgov all``.
    """
    out = subprocess.run(
        ["git", "log", f"{base}..HEAD", "--format=%B%x00"],
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd,
    )
    if out.returncode != 0:
        return []
    return [msg for msg in out.stdout.split("\x00") if msg.strip()]


def check_no_skip_ci_directives(messages: list[str]) -> list[Finding]:
    """None of the current branch's commits may carry a GitHub skip-CI directive.

    A commit titled e.g. ``fix: wip [skip ci]`` is a reasonable way to save CI minutes
    on an intermediate push — the danger is squash-merging *without* overriding the
    default body (which GitHub fills by concatenating every squashed commit's message),
    letting the directive ride along into the commit that lands on main and silently
    suppress that push's CI run.
    """
    findings: list[Finding] = []
    for msg in messages:
        lowered = msg.lower()
        hit = next((d for d in _SKIP_CI_DIRECTIVES if d in lowered), None)
        if hit is None:
            continue
        subject = msg.strip().splitlines()[0] if msg.strip() else msg
        findings.append(
            Finding(
                "git-log",
                "skip-ci-directive",
                subject,
                f"commit {subject!r} contains {hit!r} — if this PR is squash-merged without "
                "an explicit --subject/--body override, GitHub's default concatenated body "
                "carries the directive into the main commit and silently suppresses that "
                "push's CI. Clean the commit message or pass --subject/--body on merge.",
            )
        )
    return findings
