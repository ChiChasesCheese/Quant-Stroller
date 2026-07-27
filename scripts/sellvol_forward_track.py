#!/usr/bin/env python
"""Daily sell-vol paper-forward tick (qs-y1na) — cron entry point.

Replays every accumulated Deribit chain snapshot through the paper options broker and
persists the resulting forward track. Run AFTER the chain archiver so the day's snapshot is
already on disk (``scripts/deribit_chain_archive.py``, cron 07:50 / 08:30 UTC).

Idempotent by construction: the track is a deterministic replay of an immutable snapshot log,
so running twice in a day produces the same file. The track lives OUTSIDE the git worktree
(``$QUANT_PAPERTRACK``, default ``~/.quant/papertrack``) for the same reason the canonical
ledger does — a CI checkout's ``git clean`` must not be able to delete the record.

This record is NOT an experiment ledger row. The ledger holds GATE VERDICTS; this holds what
a paper book actually did. Conflating them would let a track record masquerade as a passed
gate — the pod has not passed one.

    uv run python scripts/sellvol_forward_track.py [--currency BTC] [--lake <path>]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quant.papertrack.sellvol_forward import persist_track, replay_forward


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--currency", default="BTC")
    ap.add_argument("--lake", type=Path, default=None, help="data_lake root (chain snapshots)")
    ap.add_argument("--track-root", type=Path, default=None, help="override $QUANT_PAPERTRACK")
    ap.add_argument("--cash", type=float, default=100_000.0)
    ap.add_argument("--target-dte", type=float, default=7.0)
    args = ap.parse_args()

    track = replay_forward(
        currency=args.currency,
        root=args.lake,
        cash=args.cash,
        target_dte=args.target_dte,
    )
    name = f"sellvol_{args.currency.lower()}"
    if not track.days:
        print(f"{name}: no snapshots available — nothing to replay")
        return

    path = persist_track(track, root=args.track_root, name=name)
    last = track.days[-1]
    print(
        f"{name}: {len(track.days)} days → {path}\n"
        f"  latest {last.day}: equity {last.equity:,.2f} · margin {last.margin_used:,.2f} "
        f"· {last.n_positions} positions · {last.action}"
    )


if __name__ == "__main__":
    main()
