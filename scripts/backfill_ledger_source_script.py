#!/usr/bin/env python
"""One-time: backfill ``source_script`` on existing mirror-ledger rows (qs-6yyk.25).

``source_script`` is now captured automatically for every NEW row (``run_experiment`` resolves
its own caller — see ``quant.experiment.harness._resolve_source_script``), but the 449 rows
that already existed when the column was added carry no such information — that data was never
recorded, so it cannot be recovered from the ledger itself. This script reconstructs it the same
way the clutter audit (R5/R6) did by hand: match each row's ``family`` (and, best-effort,
``exp_id``) against the string literals ``research/**/*.py`` scripts actually write via
``run_experiment(..., family=...)`` / ``family="..."`` dict entries — resolved through simple
module-level ``FAMILY = "..."``-style indirection (the pattern most pods use), never through
anything dynamic (f-strings, loop-built names): a false positive here would misattribute a
verdict, which is worse than an honest "unmatched".

A family literal that appears in more than one script (a shared benchmark family like
``cn_ew_bench``, or a family two generations of the same pod both wrote) is reported
**ambiguous**, not guessed at — the whole point of this column is to be TRUSTWORTHY, not merely
populated.

Scope (qs-6yyk.25 AC): runs against the **in-repo mirror only**
(``research/ledger_snapshot.parquet``). It deliberately does NOT touch the canonical ledger
(``~/.quant/ledger``, ADR-0009) — that lives outside every worktree, shared across sessions on
a machine, and a script sitting in a worktree has no business rewriting shared host state.
Backfilling canonical is the same idea applied to a different root — a one-liner for whoever
operates that machine:

    uv run python -c "
    from pathlib import Path
    from scripts.backfill_ledger_source_script import backfill, build_family_index, PROJECT_ROOT
    from quant.experiment.ledger import LedgerRoot, load_ledger
    df = load_ledger(LedgerRoot.canonical())
    df, summary = backfill(df, build_family_index(PROJECT_ROOT / 'research'))
    print(summary)
    # then write df back out per your own promotion path — never done here automatically."

    uv run python scripts/backfill_ledger_source_script.py [--dry-run]
"""

from __future__ import annotations

import argparse
import ast
import os
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pandas as pd

from quant.config import PROJECT_ROOT

MIRROR_SNAPSHOT = PROJECT_ROOT / "research" / "ledger_snapshot.parquet"
SEARCH_ROOT = PROJECT_ROOT / "research"


def _string_consts(tree: ast.Module) -> dict[str, str]:
    """Module-level ``NAME = "literal"`` bindings — the ``FAMILY = "..."`` indirection most
    pods use instead of writing the literal at every call site."""
    consts: dict[str, str] = {}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    consts[target.id] = node.value.value
    return consts


def _resolve(node: ast.expr, consts: dict[str, str]) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and node.id in consts:
        return consts[node.id]
    return None


def literals_in_script(path: Path) -> tuple[set[str], set[str]]:
    """``(family literals, exp_id literals)`` a script writes via ``run_experiment``-shaped
    calls — ``family=``/``exp_id=`` keyword args and ``"family"``/``"exp_id"`` dict entries,
    resolved through :func:`_string_consts`. A syntax error or unreadable file yields nothing
    rather than raising — a stray non-UTF8 fixture must not abort the whole backfill."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (SyntaxError, UnicodeDecodeError, OSError):
        return set(), set()
    consts = _string_consts(tree)
    families: set[str] = set()
    exp_ids: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "family":
                    v = _resolve(kw.value, consts)
                    if v:
                        families.add(v)
                elif kw.arg == "exp_id":
                    v = _resolve(kw.value, consts)
                    if v:
                        exp_ids.add(v)
        elif isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values, strict=False):
                if isinstance(k, ast.Constant) and k.value == "family":
                    r = _resolve(v, consts)
                    if r:
                        families.add(r)
                elif isinstance(k, ast.Constant) and k.value == "exp_id":
                    r = _resolve(v, consts)
                    if r:
                        exp_ids.add(r)
    return families, exp_ids


@dataclass(frozen=True, slots=True)
class LiteralIndex:
    family: dict[str, list[str]]
    exp_id: dict[str, list[str]]


def build_family_index(root: Path) -> LiteralIndex:
    """``literal -> sorted repo-relative scripts that declare it``, over every ``*.py`` under
    ``root`` (``research/`` by default — the zone the clutter audit covers)."""
    family: dict[str, list[str]] = defaultdict(list)
    exp_id: dict[str, list[str]] = defaultdict(list)
    for path in sorted(root.rglob("*.py")):
        rel = str(path.relative_to(PROJECT_ROOT))
        fams, eids = literals_in_script(path)
        for f in fams:
            family[f].append(rel)
        for e in eids:
            exp_id[e].append(rel)
    return LiteralIndex(dict(family), dict(exp_id))


def backfill(df: pd.DataFrame, index: LiteralIndex) -> tuple[pd.DataFrame, dict[str, object]]:
    """Fill ``source_script`` for rows that lack it. Returns the updated frame plus a summary
    dict (``filled``/``ambiguous``/``unmatched`` counts and the ambiguous/unmatched detail rows)
    — printed by ``main``, also useful for the canonical one-off (see module docstring)."""
    out = df.copy()
    if "source_script" not in out.columns:
        out["source_script"] = None
    filled = 0
    ambiguous: list[dict[str, object]] = []
    unmatched: list[dict[str, object]] = []
    for i, row in out.iterrows():
        if pd.notna(row.get("source_script")):
            continue  # already attributed (a new row, or a prior partial backfill)
        family = str(row.get("family", "")) or None
        exp_id = str(row.get("exp_id", "")) or None
        candidates = list(index.family.get(family, ())) if family else []
        via = "family"
        if not candidates and exp_id:
            candidates = list(index.exp_id.get(exp_id, ()))
            via = "exp_id"
        if len(candidates) == 1:
            out.at[i, "source_script"] = candidates[0]
            filled += 1
        elif len(candidates) > 1:
            ambiguous.append(
                {"exp_id": exp_id, "family": family, "via": via, "candidates": candidates}
            )
        else:
            unmatched.append({"exp_id": exp_id, "family": family})
    summary = {
        "filled": filled,
        "ambiguous": len(ambiguous),
        "unmatched": len(unmatched),
        "ambiguous_detail": ambiguous,
        "unmatched_detail": unmatched,
    }
    return out, summary


def _print_summary(summary: dict[str, object]) -> None:
    print(
        f"filled={summary['filled']}  ambiguous={summary['ambiguous']}  "
        f"unmatched={summary['unmatched']}"
    )
    ambiguous_detail = summary["ambiguous_detail"]
    assert isinstance(ambiguous_detail, list)
    if ambiguous_detail:
        print("\nambiguous (family/exp_id literal shared by >1 script — left None):")
        for item in ambiguous_detail[:20]:
            print(f"  {item['exp_id']!s:30s} family={item['family']!s:30s} via={item['via']}")
            for c in item["candidates"]:  # type: ignore[union-attr]
                print(f"      - {c}")
        if len(ambiguous_detail) > 20:
            print(f"  ... and {len(ambiguous_detail) - 20} more")
    unmatched_detail = summary["unmatched_detail"]
    assert isinstance(unmatched_detail, list)
    if unmatched_detail:
        print(f"\nunmatched: {len(unmatched_detail)} rows — no script declares that literal")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--snapshot", type=Path, default=MIRROR_SNAPSHOT)
    ap.add_argument("--search-root", type=Path, default=SEARCH_ROOT)
    ap.add_argument("--dry-run", action="store_true", help="report, write nothing")
    args = ap.parse_args()

    if not args.snapshot.is_file():
        print(f"no mirror snapshot at {args.snapshot} — nothing to backfill")
        return 1

    df = pd.read_parquet(args.snapshot)
    index = build_family_index(args.search_root)
    updated, summary = backfill(df, index)
    _print_summary(summary)

    if args.dry_run:
        print(f"\n(DRY RUN — {args.snapshot} left unchanged)")
        return 0

    tmp = args.snapshot.with_suffix(f".{os.getpid()}.tmp")
    updated.to_parquet(tmp, index=False)
    os.replace(tmp, args.snapshot)  # atomic swap: a concurrent reader never sees a half file
    print(f"\nwrote {args.snapshot}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
