"""ideas — the hard gate "one explainer page per ledger family".

A hard deliverable of for-agents.md, turned from prose into mechanism: every family appearing in
the ledger must be in the ``ideas.pages`` mapping of ``config/docsgov.json`` — mapped to a page
(which must exist and be wired into the mkdocs nav and ideas/index.md), or explicitly ``null``
(existing ones grandfathered: the debt is visible, not blocking).
A new family that is not registered -> CI red, and the error text tells the agent what to do.

The core logic is a pure function (takes a family set); the only third-party dependency (pandas)
for collecting families from the 195 ledger parquets is isolated in a lazy import inside
:func:`collect_families`, used only by the CLI entry — the rest of the module stays stdlib-only
with zero quant.* coupling.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from quant.docsgov.refs import Finding


def collect_families(ledger: Path) -> set[str]:
    """Distinct ``family`` values in a ledger (lazy pandas).

    Accepts either the single-file git mirror (``research/ledger_snapshot.parquet``) or a
    directory of per-run parquets — the same two shapes
    :func:`quant.experiment.ledger.load_ledger` reads. The mirror is what CI and the docs
    build have: since ADR-0009 the canonical ledger lives OUTSIDE the worktree
    (``~/.quant/ledger``), so pointing this gate at the old in-repo ``research/ledger/``
    directory silently collected zero families and the gate passed vacuously."""
    import pandas as pd  # the module's single third-party touchpoint, CLI-only

    files = [ledger] if ledger.is_file() else sorted(ledger.glob("*.parquet"))
    families: set[str] = set()
    for p in files:
        try:
            col = pd.read_parquet(p, columns=["family"])["family"]
        except Exception:
            continue  # schema-tolerant: a ledger row without family is not this gate's job
        families.update(str(f) for f in col.dropna().unique())
    return families


def check_ideas(root: Path, config: dict[str, Any], *, families: set[str]) -> list[Finding]:
    mapping: dict[str, Any] = config.get("ideas", {}).get("pages", {})
    findings: list[Finding] = []
    nav = (root / "mkdocs.yml").read_text() if (root / "mkdocs.yml").is_file() else ""
    index_p = root / "docs/ideas/index.md"
    index = index_p.read_text() if index_p.is_file() else ""

    for fam in sorted(families):
        if fam not in mapping:
            findings.append(
                Finding(
                    "config/docsgov.json",
                    "ideas",
                    fam,
                    "new ledger family with no ideas mapping — write docs/ideas/<page-name>.md "
                    "from docs/ideas/_template.md, wire it into mkdocs.yml nav and "
                    "docs/ideas/index.md, then register it under ideas.pages "
                    "(or map to null with a reason for a deliberate grandfather)",
                )
            )
            continue
        page = mapping[fam]
        if page is None:
            continue  # explicit grandfather: visible debt, not a gate failure
        page_path = root / str(page)
        if not page_path.is_file():
            findings.append(Finding(str(page), "ideas", fam, "mapped ideas page does not exist"))
            continue
        rel_in_docs = Path(str(page)).relative_to("docs").as_posix()
        missing = []
        if rel_in_docs not in nav:
            missing.append("mkdocs.yml nav")
        if page_path.name not in index:
            missing.append("docs/ideas/index.md")
        if missing:
            findings.append(
                Finding(
                    str(page),
                    "ideas",
                    fam,
                    f"page exists but is not wired into: {', '.join(missing)}",
                )
            )
    return findings
