"""Compile ``changelog.d/*.md`` fragments into ``docs/changelog.md`` (qs-t2s2).

Why this exists: ``docs/changelog.md`` used to be the PR-editing surface itself — every PR
inserted its entry at the same anchor (right after the header). That is a structural
serialization point for parallel development: N PRs open at once all touch the same lines, so
merging any one makes the rest DIRTY and forces a rebase + full CI re-run (2026-07-27 overnight
clearing session: 11 parallel PRs, 7 rebase round-trips, CI cost O(N^2) on 4 self-hosted
runners). ``changelog.d/`` fixes the storage format: every PR instead writes its own new file
under ``changelog.d/<ticket-or-#PR>.md`` (see ``changelog.d/_template.md`` for the expected
shape), which is structurally conflict-free — two PRs adding two different new files never
touch the same line, so rebasing one onto the other after a merge just works.

This script is the other half: it aggregates the accumulated fragments into
``docs/changelog.md`` (newest-first, inserted right after the existing preamble / before the
first ``## `` entry) and deletes the fragments it compiled, so they don't sit around forever or
get double-counted on the next compile pass.

Not towncrier: see the module docstring of :mod:`quant.docsgov.changelog` for why — in short,
``docsgov`` is a stdlib-only, zero-``uv sync`` gate (enforced by
``tests/docsgov/test_docsgov_module.py``), and pulling in a third-party package (even just to
shell out to its CLI) breaks that invariant the same way the griffe/prefect version clash did
for the docs extras. The aggregation logic here is simple enough (concatenate + sort by date +
splice) that stdlib covers it.

Usage:
    uv run python -m scripts.changelog_compile              # compile + delete fragments
    uv run python -m scripts.changelog_compile --check       # exit 1 if fragments are pending
    uv run python -m scripts.changelog_compile --dry-run     # print result, touch nothing

When this runs: manually, as its own docs-only PR — mirroring the existing
``scripts/refresh_ticket_mirror.sh`` pattern (see ``CLAUDE.md``'s "Doc-knowledge rounds"). There
is deliberately no CI automation pushing straight to ``main``: this repo's CI runners only need
``contents: read`` today, and auto-committing compiled changelog changes would need
``contents: write`` plus a bot identity for no real benefit — fragments are cheap to leave
sitting in the tree between compiles (they don't conflict with anything), so a human running
this before/around a release is enough. Whoever compiles reviews the resulting diff to
``docs/changelog.md`` like any other doc change, then it goes through the normal rebase-merge
docs-only flow.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))  # path bootstrap must run before the quant.* import below

from quant.docsgov.changelog import CHANGELOG_PATH, FRAGMENT_DIR, discover_fragments  # noqa: E402

_ENTRY_DATE = re.compile(r"^##\s+(\d{4}-\d{2}-\d{2})", re.MULTILINE)
#: Same regex family as ``quant.docsgov.changelog._PR_REF``, but capturing the digits — used
#: here to recover a *number* to sort by, not just to detect presence of a link.
_PR_REF = re.compile(r"#(\d+)|/pull/(\d+)")


def _entry_date(text: str) -> str:
    """First ``## YYYY-MM-DD ...`` heading's date, or ``""`` (sorts last) if absent."""
    m = _ENTRY_DATE.search(text)
    return m.group(1) if m else ""


def _pr_number(text: str) -> int | None:
    """Highest PR number referenced anywhere in a fragment's text, or ``None`` if none found.

    A fragment can mention more than one PR number — its own (in the ``(ticket,#NNN)`` title
    convention, per ``changelog.d/_template.md``) plus, in passing, sibling tickets it built on
    top of (e.g. "... reuses qs-x8s7, #587"). The fragment's OWN PR is always the highest number
    mentioned: a cross-reference points backward to an already-merged PR, never forward to one
    that doesn't exist yet at the time this fragment was written. Taking the max is therefore a
    correct — not just convenient — way to recover "which PR does this fragment belong to" from
    free text, and it's robust to a fragment that (by omission or bug) never states its own PR
    number in the conventional slot, as long as it's mentioned anywhere in the body.
    """
    nums = [int(a or b) for a, b in _PR_REF.findall(text)]
    return max(nums) if nums else None


def compile_fragments(root: Path = ROOT) -> tuple[list[Path], str]:
    """Read fragments + the current changelog, return (fragments compiled, new changelog text).

    Pure/no side effects (no writes, no deletes) — callable from tests with a tmp_path root.
    Newest-first: fragments are sorted by their own ``## YYYY-MM-DD`` date, descending, ties
    broken by PR number (:func:`_pr_number`), descending — same-day fragments compile in merge
    order, which filename alphabetical order does NOT track (e.g. ``qs-cyre.md`` (#591) would
    sort ahead of ``qs-l8e2.md`` (#585) by filename despite merging six PRs later). A fragment
    with no parsable PR number anywhere in its body sorts last within its date bucket (warned to
    stderr) rather than silently landing at an arbitrary position. Spliced in right before the
    first existing ``## `` entry (i.e. right after the preamble) — same "newest entry on top"
    convention the file already used when it was edited by hand.
    """
    fragments = discover_fragments(root)
    changelog_path = root / CHANGELOG_PATH
    original = changelog_path.read_text(encoding="utf-8")
    if not fragments:
        return [], original

    entries = [(p, p.read_text(encoding="utf-8").strip()) for p in fragments]

    def _sort_key(entry: tuple[Path, str]) -> tuple[str, int]:
        path, text = entry
        pr = _pr_number(text)
        if pr is None:
            print(
                f"WARNING: {path.name} has no parsable PR number (#NNN or /pull/NNN) anywhere "
                "in its body; sorting last within its date bucket",
                file=sys.stderr,
            )
            pr = -1
        return (_entry_date(text), pr)

    entries.sort(key=_sort_key, reverse=True)
    block = "\n\n".join(text for _, text in entries) + "\n\n"

    lines = original.splitlines(keepends=True)
    insert_at = next((i for i, line in enumerate(lines) if line.startswith("## ")), len(lines))
    new_text = "".join(lines[:insert_at]) + block + "".join(lines[insert_at:])
    return [p for p, _ in entries], new_text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--check",
        action="store_true",
        help=f"exit 1 if any fragment is pending under {FRAGMENT_DIR}/ (no writes)",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="print the compiled changelog to stdout; don't write or delete anything",
    )
    args = ap.parse_args(argv)

    fragments, new_text = compile_fragments(ROOT)

    if args.check:
        if fragments:
            print(f"{len(fragments)} pending fragment(s) in {FRAGMENT_DIR}/:")
            for p in fragments:
                print(f"  {p.relative_to(ROOT)}")
            return 1
        print(f"{FRAGMENT_DIR}/: clean, nothing pending")
        return 0

    if not fragments:
        print(f"{FRAGMENT_DIR}/: nothing to compile")
        return 0

    if args.dry_run:
        print(new_text)
        return 0

    (ROOT / CHANGELOG_PATH).write_text(new_text, encoding="utf-8")
    for p in fragments:
        p.unlink()
    print(f"compiled {len(fragments)} fragment(s) into {CHANGELOG_PATH}:")
    for p in fragments:
        print(f"  {p.relative_to(ROOT)} (deleted)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
