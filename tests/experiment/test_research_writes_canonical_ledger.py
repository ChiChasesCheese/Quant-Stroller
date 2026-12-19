"""Research scripts must write the canonical ledger, not the retired in-worktree path (the qs-ldg
call sites).

ADR-0009 / qs-ldg moved the ledger out of the git worktree: the canonical copy lives in
``$QUANT_LEDGER`` (default ``~/.quant/ledger``), one history shared by all worktrees and sessions
on a machine, and ``git clean`` can no longer wipe it -- because the cumulative multiple-testing
charge (``family_history``) is derived from that history, and **a fragmented ledger = silently
undercharging**.

But the migration only changed the library, **not the call sites**: 81 ``research/*.py`` files
still hard-code ``LEDGER = Path("research/ledger")``. So every research run wrote its verdicts
back into the per-worktree gitignored directory, re-planting the disease the ADR cured, and:

* verdicts vanish when the worktree is deleted (this repo once accumulated ~142 worktrees);
* worktree A's verdicts are invisible to worktree B -> undercharged across worktrees;
* the canonical 384 rows are therefore an **old snapshot**: it has no ``oos_n_bars`` and almost
  no ``ts_n_obs``, and those two columns were added later -- not one recent research row
  reached the SoT.

A smoke ledger behind an ``os.environ`` fallback (an explicitly declared throwaway sandbox) is
the permitted exception.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

RESEARCH = Path(__file__).resolve().parents[2] / "research"

#: Hard-coded retired path used as the write root -- assigned to a ledger variable or passed
#: straight to ledger_root=.
_RETIRED = re.compile(
    r"""(
        ^\s*[A-Z_]+\s*=\s*Path\(\s*["']research/ledger["']\s*\)   # LEDGER = Path("research/ledger")
      | ledger_root\s*=\s*Path\(\s*["']research/ledger["']\s*\)   # ledger_root=Path(...)
      | ledger_root\s*=\s*["']research/ledger["']                  # ledger_root="research/ledger"
    )""",
    re.VERBOSE | re.MULTILINE,
)


def _offenders() -> list[tuple[str, int, str]]:
    hits: list[tuple[str, int, str]] = []
    for path in sorted(RESEARCH.glob("*.py")):
        for n, line in enumerate(path.read_text().splitlines(), start=1):
            if "os.environ" in line:  # explicit sandbox smoke ledger — allowed
                continue
            if _RETIRED.search(line):
                hits.append((path.name, n, line.strip()))
    return hits


def test_no_research_script_writes_the_retired_in_worktree_ledger() -> None:
    offenders = _offenders()
    assert not offenders, (
        "these research scripts write verdicts to the retired in-worktree ledger, so they never "
        "reach the canonical history the cumulative DSR charge is derived from — use "
        "LedgerRoot.canonical():\n" + "\n".join(f"  {f}:{n}  {src}" for f, n, src in offenders)
    )


@pytest.mark.parametrize("script", ["macro_vol_target_e2e.py", "high52w_timing_e2e.py"])
def test_the_readjudicated_scripts_target_canonical(script: str) -> None:
    """The two scripts re-judged this round in particular must not regress -- their verdicts are
    the corrected record."""
    assert "LedgerRoot.canonical()" in (RESEARCH / script).read_text()
