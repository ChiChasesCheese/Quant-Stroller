"""Soft reminder on strategy changes: CI flags PRs that touch strategy/factor code without ledger
evidence. It only posts a comment; it never blocks.

**Deliberately not a hard gate.** In this repo, code and the actual run often land in different
PRs, even on different hosts (fornax GPU/CN data live only there): a new factor/strategy is one
PR, and running the battery to write the verdict into the ledger is often a separate follow-up PR
(this session did exactly that several times). Requiring "both in the same PR" would classify a
workflow that is already in use and reasonable as a violation, and generate many false positives.

The real hard gate is `tests/test_ledger_integrity.py` (schema/value integrity of the existing
ledger, run in the regular pytest CI) -- it guarantees that existing ledger rows cannot be forged
and have all fields. This script is only a reminder: if a PR looks like new strategy/factor work
but does not touch the ledger at all, leave a PR comment asking "is this exploratory code, or will
the verdict follow in a later PR?" -- a human/agent judges whether that is reasonable; merging is
not blocked.

Usage (called from CI, see .github/workflows/ci.yml):
    uv run python scripts/check_strategy_ledger.py --base origin/main
The exit code is always 0 (advisory only); when there is a signal, the reminder text is printed
to stdout and the CI step decides from that whether to run `gh pr comment`.
"""

from __future__ import annotations

import argparse
import re
import subprocess

# Paths classed as "new strategy/factor changes": concrete alpha formula implementations, all
# strategy code, and flat re-runnable scripts under research/ (battery/sweep/e2e, per the code-zone
# convention in research/README.md).
_STRATEGY_PATTERNS = (
    re.compile(r"^src/quant/alpha/.*\.py$"),
    re.compile(r"^src/quant/strategy/.*\.py$"),
    re.compile(r"^research/[^/]+\.py$"),
)
# Registry/infrastructure code -- not a "new strategy", so changing it should not trigger the
# reminder (catalog/metadata/reusable shells).
_INFRA_ALPHA_FILES = frozenset(
    {
        "src/quant/alpha/catalog.py",
        "src/quant/alpha/library.py",
        "src/quant/alpha/base.py",
        "src/quant/alpha/spec.py",
        "src/quant/alpha/providers.py",
        "src/quant/alpha/__init__.py",
    }
)
_LEDGER_PATTERN = re.compile(r"^research/ledger/.*\.parquet$")


def classify(changed_files: list[str]) -> bool:
    """True = the diff touches strategy-related code with no ledger evidence -- worth a reminder."""
    touched_strategy = any(
        f not in _INFRA_ALPHA_FILES and any(p.match(f) for p in _STRATEGY_PATTERNS)
        for f in changed_files
    )
    if not touched_strategy:
        return False
    return not any(_LEDGER_PATTERN.match(f) for f in changed_files)


def _changed_files(base: str) -> list[str]:
    out = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    return [line for line in out.stdout.splitlines() if line]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="origin/main", help="base ref to compare against")
    args = ap.parse_args()

    changed = _changed_files(args.base)
    if classify(changed):
        print("FLAG=true")
        print(
            "This PR changes strategy/factor code but adds no `research/ledger/*.parquet` verdict row.\n"
            "If this is an exploratory code change (not run yet, or the verdict will follow in a\n"
            "separate PR -- a common cadence in this repo, especially for experiments on fornax data),\n"
            "you can ignore this reminder; if a verdict is due, add a\n"
            "`research/ledger/` entry before merging."
        )
    else:
        print("FLAG=false")
        print("(no strategy-without-ledger signal)")


if __name__ == "__main__":
    main()
