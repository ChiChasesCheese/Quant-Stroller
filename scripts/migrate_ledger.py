#!/usr/bin/env python
"""One-time: move the experiment ledger out of the git worktree (qs-ldg / ADR-0009).

Before: ``research/ledger/*.parquet`` — hundreds of data files committed to the CODE repo,
one copy per worktree, wipeable by ``git clean``, and (worst) a run could silently write to
some other root and leave the cumulative Deflated-Sharpe charge under-counted.

After: the canonical ledger lives at ``$QUANT_LEDGER`` (default ``~/.quant/ledger``), shared
by every worktree and session on the machine; the repo keeps only a DERIVED single-file
snapshot (``research/ledger_snapshot.parquet``) that cloud-side read-only consumers (web
console, docs build) read — the same shape beads already uses (dolt = SoT, tickets.jsonl =
git mirror).

Safe and reversible: rows are COPIED (originals stay on disk), and the git step only removes
them from the INDEX (``git rm --cached``) — nothing is deleted from your working tree.

    uv run python scripts/migrate_ledger.py --dry-run
    uv run python scripts/migrate_ledger.py
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quant.experiment.ledger import LedgerRoot, load_ledger

LEGACY = Path("research/ledger")
SNAPSHOT = Path("research/ledger_snapshot.parquet")


def copy_into_canonical(legacy: Path, target: Path, *, dry_run: bool) -> int:
    files = sorted(legacy.glob("*.parquet"))
    if not dry_run:
        target.mkdir(parents=True, exist_ok=True)
    added = 0
    for f in files:
        out = target / f.name
        if out.exists():
            continue
        added += 1
        if dry_run:
            continue
        tmp = target / f".{f.stem}.{os.getpid()}.migrate.tmp"
        shutil.copyfile(f, tmp)
        os.replace(tmp, out)  # atomic: a reader never sees a half file
    print(f"  {len(files)} legacy rows · {added} newly copied into {target}")
    return added


def write_snapshot(source: LedgerRoot, snapshot: Path, *, dry_run: bool) -> int:
    df = load_ledger(source)
    if df.empty:
        print("  canonical ledger empty — no snapshot written")
        return 0
    if not dry_run:
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        tmp = snapshot.with_suffix(f".{os.getpid()}.tmp")
        df.to_parquet(tmp, index=False)
        os.replace(tmp, snapshot)
    print(f"  snapshot: {len(df)} rows → {snapshot}")
    return len(df)


def untrack_legacy(legacy: Path, *, dry_run: bool) -> None:
    """Remove the data files from the git INDEX only — they stay in the working tree."""
    tracked = subprocess.run(
        ["git", "ls-files", str(legacy)], capture_output=True, text=True
    ).stdout.split()
    if not tracked:
        print("  legacy ledger already untracked")
        return
    print(f"  {len(tracked)} files tracked in git → git rm --cached (files kept on disk)")
    if not dry_run:
        subprocess.run(["git", "rm", "--cached", "-q", "--", *tracked], check=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true", help="report, change nothing")
    ap.add_argument("--legacy", type=Path, default=LEGACY)
    ap.add_argument("--snapshot", type=Path, default=SNAPSHOT)
    args = ap.parse_args()

    canonical = LedgerRoot.canonical()
    print(f"canonical ledger → {canonical.path}{'  (DRY RUN)' if args.dry_run else ''}")
    if args.legacy.is_dir():
        copy_into_canonical(args.legacy, canonical.path, dry_run=args.dry_run)
    else:
        print(f"  no legacy dir at {args.legacy} — nothing to copy")
    write_snapshot(canonical, args.snapshot, dry_run=args.dry_run)
    untrack_legacy(args.legacy, dry_run=args.dry_run)
    print(
        "done. Next: commit the snapshot + .gitignore entry. "
        "The legacy directory stays on disk — delete it only once you trust the migration."
    )


if __name__ == "__main__":
    main()
