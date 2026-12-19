"""changelog — hard gate from code change -> changelog fragment (qs-t2s2: a towncrier-style fragment directory).

Contract (upgrades the old narrative advisory to a hard gate, qs-4dk; the storage format was
changed from top-of-file insertion in a single file to a fragment directory in qs-t2s2): any PR
that changes ``src/quant/**/*.py`` **must add a ``changelog.d/<ticket-or-#PR>.md`` fragment file
in the same PR** (not edit ``docs/changelog.md`` itself), and the fragment must carry a **PR link
(#NNN or /pull/NNN) + at least one bullet (``- ...``)**.

Why a directory instead of a single file: ``docs/changelog.md`` used to be a single file where
"everyone appends to the same anchor (after the ``---`` below the title)" -- under parallel
development that is a structural serial point: N simultaneously open PRs conflict with each other,
and merging one forces the other N-1 to rebase (measured in the 2026-07-27 overnight ticket
cleanup: 11 parallel PRs, 7 rebase round trips, CI cost O(N^2)). A fragment directory has each PR
write its own new file, structurally conflict-free. At release time :mod:`scripts.changelog_compile`
(pure stdlib, see that module) aggregates the fragments into ``docs/changelog.md`` and deletes the
aggregated fragments -- ``docs/changelog.md`` itself remains the single source-of-truth artifact,
it is just no longer where editing happens.

Why not use towncrier directly (repo discipline requires evaluating reuse first): the top-level
imports of the docsgov package are enforced by ``tests/docsgov/test_docsgov_module.py`` to be
stdlib-only and to import no non-docsgov ``quant.*`` module -- so that CI's light job can run the
hard gates with ``PYTHONPATH=src python3 -m quant.docsgov`` with zero ``uv sync``. towncrier is a
third-party package; whether imported or called via ``subprocess``, it requires being installed
into some env first -- directly violating this "zero-dependency hard gate" architectural
invariant, and not merely an avoidable annoyance like "version clash with griffe" (see the
griffe pollution ticket opened at the same time, another instance of the same class of problem).
Our entry format (Chinese `## date · title (ticket, #PR)` + three bullet sections for
added/changed/fixed) also does not fit towncrier's issue-number file names + category-suffix
model, so forcing it would gain little. So this ticket uses a few dozen lines of stdlib
aggregation logic (see :mod:`scripts.changelog_compile`) + this file's changed criterion, adding
no dependency.

Mechanism: pure text matching, importing no non-docsgov ``quant.*`` module; it takes the git
diff's ``changed`` list (``narrative.changed_files``) + the paths of the fragment files added or
changed in this PR (those in ``changed`` that match ``changelog.d/*.md`` and are not reserved
names) + the added lines of those fragments (``added_fragment_lines``), and emits structured
:class:`Finding` objects. Research conclusions (which alphas live/die) still go through the
research-log's soft advisory, not this gate.

PR-link criterion hardening (review-fix batch, after qs-t2s2): the original criterion only
required "any ``#\\d+``" to appear in the fragment's added lines, and qs-uou4 slipped through the
gate with a line in its fragment like "reuses qs-x8s7's ... (qs-spuj, #587)" -- that is the PR
number of **another ticket**, not its own. On ``pull_request`` events CI passes
``${{ github.event.pull_request.number }}`` in through the ``DOCSGOV_PR_NUMBER`` env var (see
``.github/workflows/ci.yml`` and ``__main__.py``); when ``check_changelog`` receives it, it
tightens the criterion to "must be this PR's own number" (the ``expected_pr`` parameter of
:func:`check_changelog`). When run locally / without a PR number (``expected_pr=None``) it falls
back to the original criterion -- a hard gate must not block legitimate local self-checks just
because a CI-only variable is missing from the local environment.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from quant.docsgov.narrative import touched_capability_code
from quant.docsgov.refs import Finding

#: Fragment directory (repo root, not under docs/** -- matches the ticket wording, and also keeps mkdocs's docs_dir from picking it up).
FRAGMENT_DIR = "changelog.d"
#: Aggregated artifact, the write target of ``scripts.changelog_compile``; the skeleton gate in ``preamble.py`` recognises this path too.
CHANGELOG_PATH = "docs/changelog.md"
#: Fragment path: ``changelog.d/<name>.md``. File names starting with ``_`` (such as
#: ``_template.md``) are reserved names -- template/readme files, not entries to aggregate; both
#: the criterion and the compile script must skip them.
_FRAGMENT_PATH_RE = re.compile(r"^changelog\.d/([^/]+)\.md$")
#: PR reference: ``#123`` or a GitHub PR URL ``/pull/123`` -- GitHub auto-renders ``#123`` as a link.
_PR_REF = re.compile(r"#\d+|/pull/\d+")


def is_changelog_fragment(path: str) -> bool:
    """True = ``path`` is a changelog fragment awaiting aggregation (excluding ``_``-prefixed reserved names)."""
    m = _FRAGMENT_PATH_RE.match(path)
    return m is not None and not m.group(1).startswith("_")


def added_fragment_lines(base: str) -> list[str]:
    """The added lines (leading ``+`` stripped) of every fragment file this PR touches in ``base...HEAD``.

    First take the paths changed under ``changelog.d/``, filter out reserved names, then run diff
    per file -- so a casual wording tweak to the template/readme files does not pollute what the
    criterion looks at, "does this fragment have a bullet + PR link".
    When git fails (a CI shallow checkout lacking the ``origin/main`` ref -> exit 128) it degrades
    gracefully to empty, the same strategy as :func:`quant.docsgov.narrative.changed_files` -- with
    no diff it produces no finding, and never lets ``docsgov all`` crash on one git call.
    """
    names = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...HEAD", "--", FRAGMENT_DIR],
        capture_output=True,
        text=True,
        check=False,
    )
    if names.returncode != 0:
        return []

    lines: list[str] = []
    for path in names.stdout.splitlines():
        if not path or not is_changelog_fragment(path):
            continue
        out = subprocess.run(
            ["git", "diff", f"{base}...HEAD", "--", path],
            capture_output=True,
            text=True,
            check=False,
        )
        if out.returncode != 0:
            continue
        lines.extend(
            line[1:]
            for line in out.stdout.splitlines()
            if line.startswith("+") and not line.startswith("+++")
        )
    return lines


def check_changelog(
    changed: list[str],
    *,
    fragment_added_lines: list[str] | None = None,
    expected_pr: str | None = None,
) -> list[Finding]:
    """src/quant code changed without adding a changelog fragment in the same PR (with PR link + bullet) -> hard finding.

    Args:
        changed: the list of files changed by this PR (``narrative.changed_files``).
        fragment_added_lines: the added lines of the ``changelog.d/*.md`` fragments this PR
            touches (``added_fragment_lines``).
        expected_pr: this PR's number on GitHub (a digits-only string, from CI's
            ``DOCSGOV_PR_NUMBER`` env var, see ``__main__.py``). When given, the criterion is
            tightened from "any ``#\\d+``" to "must be **this PR's own** number" -- otherwise, as
            with qs-uou4, a fragment that references another ticket's PR number (e.g. "reuses
            qs-x8s7's ..., see #587") could slip through while its own PR number was never
            written into the fragment. When run locally (no PR number, ``expected_pr=None``) it
            falls back to the original criterion: only "any ``#\\d+`` appears in the fragment",
            because during local development the PR number may not exist yet -- this gate is a
            hard gate and must not block legitimate local self-checks just because it cannot run
            locally.
    """
    if not touched_capability_code(changed):
        return []  # not a code change (pure docs/tests/config) -- changelog not enforced

    fragments_touched = [f for f in changed if is_changelog_fragment(f)]
    if not fragments_touched:
        return [
            Finding(
                FRAGMENT_DIR,
                "changelog-fragment-missing",
                FRAGMENT_DIR,
                "src/quant/ code changed but no changelog fragment was added in the same PR; create "
                "`changelog.d/<ticket-or-#PR>.md` (`## date · title` + added/changed/fixed bullets + "
                "PR link #NNN; template at `changelog.d/_template.md`), which "
                "`scripts/changelog_compile.py` aggregates into docs/changelog.md at release time.",
            )
        ]

    lines = fragment_added_lines or []
    has_bullet = any(line.lstrip().startswith("- ") for line in lines)
    if expected_pr is not None:
        own_pr_re = re.compile(rf"(?:#|/pull/){re.escape(expected_pr)}(?!\d)")
        has_pr = any(own_pr_re.search(line) for line in lines)
    else:
        has_pr = any(_PR_REF.search(line) for line in lines)
    if has_bullet and has_pr:
        return []

    missing = []
    if not has_pr:
        missing.append(
            f"this PR's own PR link (#{expected_pr}) -- the number in the fragment must be this "
            "PR's own; referencing another ticket's PR number does not count"
            if expected_pr is not None
            else "PR link(#NNN)"
        )
    if not has_bullet:
        missing.append("bullet(- …)")
    return [
        Finding(
            FRAGMENT_DIR,
            "changelog-malformed",
            FRAGMENT_DIR,
            f"changelog.d/ fragment ({', '.join(fragments_touched)}) is missing {', '.join(missing)}; "
            "format = `## date · title` + added/changed/fixed bullets + PR link #NNN.",
        )
    ]


def discover_fragments(root: Path) -> list[Path]:
    """Fragment files currently on disk awaiting aggregation (reserved names excluded), sorted by file name."""
    changelog_d = root / FRAGMENT_DIR
    if not changelog_d.is_dir():
        return []
    return sorted(
        p for p in changelog_d.glob("*.md") if is_changelog_fragment(f"{FRAGMENT_DIR}/{p.name}")
    )
