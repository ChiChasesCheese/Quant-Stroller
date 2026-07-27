#!/usr/bin/env python
"""Refresh the git-tracked ledger snapshot from the canonical ledger (qs-ldg / ADR-0009).

The canonical ledger lives outside the worktree (``$QUANT_LEDGER``, default
``~/.quant/ledger``) — that is the source of truth. Cloud-side read-only consumers (web
console scoreboard, docs build) have no ``~/``, so the repo carries a DERIVED single-file
snapshot they read instead. This script regenerates it; run before publishing.

Exactly the beads pattern: ``bd``/dolt is the SoT and ``research/backlog/tickets.jsonl`` is
the git mirror refreshed by ``scripts/refresh_ticket_mirror.sh``.

    uv run python scripts/refresh_ledger_mirror.py
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quant.experiment.ledger import MIRROR_SNAPSHOT, LedgerRoot, load_ledger


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--snapshot", type=Path, default=MIRROR_SNAPSHOT)
    args = ap.parse_args()

    canonical = LedgerRoot.canonical()
    df = load_ledger(canonical)
    if df.empty:
        print(f"canonical ledger {canonical.path} is empty — snapshot left unchanged")
        return
    args.snapshot.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.snapshot.with_suffix(f".{os.getpid()}.tmp")
    df.to_parquet(tmp, index=False)
    os.replace(tmp, args.snapshot)  # atomic swap: a concurrent reader never sees a half file
    print(f"{len(df)} rows · {canonical.path} → {args.snapshot}")


if __name__ == "__main__":
    main()
