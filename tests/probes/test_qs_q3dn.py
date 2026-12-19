"""A fleet of research scripts references a disk-read path retired on 2026-07-11 and can no longer
run (qs-q3dn).

The committed bars baseline `market_data/us/stock` was retired on 2026-07-11 and replaced by the
gitignored `.baseline_cache` (populated by `quant.data.provision`). But those two disk-read
lines had been **hand-copied byte for byte** into twenty-odd scripts:

    bars = CsvBarStore(root='market_data')
    names = sorted(p.name for p in Path('market_data/us/stock').iterdir() if p.is_dir())

The moment the path moved, they all hit `FileNotFoundError` that same day -- locally and on
fornax. The consequence is not "a few scripts fewer", it is that **they can never be rerun to
reproduce their own ledger row**: a verdict that cannot be rerun is no different from research
with no verdict.

Duplicating a constant is merely a nuisance; duplicating a **data-fetch loop** makes a whole fleet
of scripts rot together. The single fetch entry point
`quant.data.provision.baseline_close_panel()` already exists (`provision=False` reads the cache
fully offline), and the migration is a mechanical replacement.

The probe is static, and it **has to** be: actually running those 31 scripts needs fornax data
and tens of minutes, and a probe nobody will run is a gate that is no gate.

**The criterion was tightened once during the fix.** At first it checked "the string
`market_data/us/stock` appears in the file", so **the comment explaining the migration would
keep it red forever** -- a migrated script still has to mention the old path to explain what it
changed. The criterion was therefore changed to check for the **executable disk-read pattern**
(`Path("market_data/us/stock")` or `CsvBarStore(root="market_data")`). This is another instance
of the same kind of mistake: **a criterion must measure behaviour, not wording.**

**Fixed (2026-08-02)**: all 34 live disk reads now go through `resolve_baseline_root()` / the
single fetch entry point. The equivalence of the name-list source was **verified before
replacing** -- the 90 names in the retired directory match `config/baseline_universe.yaml`
verbatim, while the 7 scripts hard-coding a 15/20-name universe **kept their own subset**
(`_baseline_subset`, failing loudly on a missing name), because swapping them for the entire
90-name baseline would silently change what those experiments measure.
"""

from __future__ import annotations

import re
from pathlib import Path

_RETIRED = "market_data/us/stock"
_RESEARCH = Path("research")

#: The **executable** retired disk-read pattern. Checking for the string would also count "the
#: comment explaining the migration" as debt, and then this gate could never turn green -- a gate
#: that can never turn green is not a gate, it is a wall.
_LIVE_READ = re.compile(
    r"""Path\(\s*["']market_data/us/stock["']\s*\)"""
    r"""|CsvBarStore\(\s*root\s*=\s*["']market_data["']\s*\)"""
)


def _scripts_reading_the_retired_path(root: Path = _RESEARCH) -> list[str]:
    hits: list[str] = []
    for p in sorted(root.rglob("*.py")):
        try:
            if _LIVE_READ.search(p.read_text(encoding="utf-8")):
                hits.append(str(p))
        except OSError:
            continue
    return hits


def test_no_research_script_reads_the_retired_baseline_path() -> None:
    """Core contract: the script behind every ledger row must still be rerunnable."""
    stale = _scripts_reading_the_retired_path()

    assert not stale, f"{len(stale)} scripts still reference the retired {_RETIRED}"


def test_the_path_really_is_gone_positive_control() -> None:
    """Positive control: that directory **really is** gone -- otherwise the test above is only a
    style fixation, not a defect."""
    assert not Path(_RETIRED).exists()


def test_the_single_read_entry_exists_positive_control() -> None:
    """Second positive control: the replacement entry point **already** exists and can be used
    offline -- so this is migration debt, not a capability gap.

    If this goes red, what needs fixing is the data layer and not those 31 scripts, and the shape
    of this ticket would be completely different.
    """
    from quant.data.provision import baseline_close_panel

    assert callable(baseline_close_panel)


def test_some_scripts_already_migrated_positive_control() -> None:
    """Third positive control: the migration route **has already been walked** -- at least some
    scripts are done.

    This also proves the detection above is not "every research script is a hit": it can tell
    migrated from unmigrated.
    """
    migrated = [
        p
        for p in _RESEARCH.rglob("*.py")
        if "baseline_close_panel" in p.read_text(encoding="utf-8", errors="ignore")
        and _RETIRED not in p.read_text(encoding="utf-8", errors="ignore")
    ]

    assert migrated


def test_the_tightened_criterion_still_fires_positive_control(tmp_path: Path) -> None:
    """After tightening a criterion we **must** prove it still has teeth -- otherwise "all green"
    may just mean the criterion went blind.

    This is exactly the test to add when the criterion changed from "the string appears" to
    "executable disk read": give it a real retired disk read and it must report it; give it a
    comment that merely mentions the old path and it must not.
    """
    (tmp_path / "live.py").write_text(
        'from pathlib import Path\nnames = Path("market_data/us/stock").iterdir()\n',
        encoding="utf-8",
    )
    (tmp_path / "comment_only.py").write_text(
        "# 曾经读 market_data/us/stock,已迁移到 baseline_close_panel()\n", encoding="utf-8"
    )

    hits = _scripts_reading_the_retired_path(tmp_path)

    assert [Path(h).name for h in hits] == ["live.py"]
