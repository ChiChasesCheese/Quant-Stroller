"""narrative — changelog / research-log narrative advisories (advisory, never a hard gate).

Absorbed as-is from ``scripts/check_docs_sync.py`` into the docsgov module (the script is
demoted to a thin shim; the CI contract is unchanged: first stdout line ``FLAG=true/false``).
**The reason for staying advisory is unchanged**: these two pages are narratives that need a
human to distil "why it matters", which cannot be judged mechanically from a diff; a hard block
would flag every refactor / typo fix as a violation. The machine-judgeable rules (reference
existence / ideas coverage / review deadlines) live in the three hard gates in the same package.
"""

from __future__ import annotations

import re
import subprocess

_CAPABILITY_PATTERN = re.compile(r"^src/quant/.*\.py$")
_LEDGER_PATTERN = re.compile(r"^research/ledger/.*\.parquet$")
_CHANGELOG_PATH = "docs/changelog.md"
_RESEARCH_LOG_PATH = "docs/research-log.md"


def touched_capability_code(changed_files: list[str]) -> bool:
    """True = the diff touched ``src/quant/**/*.py`` capability code. The trigger criterion of the changelog hard gate."""
    return any(_CAPABILITY_PATTERN.match(f) for f in changed_files)


def classify_changelog(changed_files: list[str]) -> bool:
    """True = the diff touched capability code but did not touch the changelog.

    Since 2026-07-14 the changelog is enforced by the :mod:`quant.docsgov.changelog` hard gate
    (changing code must record a changelog + PR link + bullet); this function remains only as a
    classifier (reused by the gate and tests) and no longer feeds the soft advisory of
    :func:`render`.
    """
    if not touched_capability_code(changed_files):
        return False
    return _CHANGELOG_PATH not in changed_files


def classify_research_log(changed_files: list[str], added_files: list[str]) -> bool:
    """True = the diff added ledger verdict files but did not touch the research-log -- worth a reminder."""
    added_ledger = any(_LEDGER_PATTERN.match(f) for f in added_files)
    if not added_ledger:
        return False
    return _RESEARCH_LOG_PATH not in changed_files


def changed_files(base: str) -> tuple[list[str], list[str]]:
    """Diff ``base...HEAD``, returning (all changed paths, newly added paths only).

    When ``base`` cannot be resolved (the ``origin/main`` ref is often missing in a CI shallow
    checkout, and the three-dot diff exits 128) it degrades gracefully to "no changes" --
    impact/narrative are the advisory layer, so with no diff they produce no finding, and must
    never let the whole ``docsgov all`` hard gate crash on one git call."""
    out = subprocess.run(
        ["git", "diff", "--name-status", f"{base}...HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode != 0:
        return [], []
    changed: list[str] = []
    added: list[str] = []
    for line in out.stdout.splitlines():
        if not line:
            continue
        status, _, path = line.partition("\t")
        if not path:
            continue
        changed.append(path)
        if status.startswith("A"):
            added.append(path)
    return changed, added


def render(base: str) -> str:
    """The advisory report the CI comment step consumes (first line = FLAG).

    The changelog is already enforced by the :mod:`quant.docsgov.changelog` hard gate and is no
    longer reminded about here (to avoid double reporting); the research-log remains a soft
    advisory -- "why a research conclusion matters" cannot be judged mechanically from a diff.
    """
    changed, added = changed_files(base)
    messages = []
    if classify_research_log(changed, added):
        messages.append(
            "This PR adds `research/ledger/*.parquet` verdict files but does not update "
            "`docs/research-log.md`.\n"
            "If this is the honest conclusion of a new research direction (confirmed/lead/rejected), "
            "per the maintenance conventions at the bottom of that page\n"
            "a row should be added to the matching table; if it is only a supplementary variant or "
            "re-check of an existing family, it can be ignored."
        )
    if messages:
        return "FLAG=true\n" + "\n\n".join(messages)
    return "FLAG=false\n(no doc-sync signal)"
