"""FINRA short-selling dual-track archiver -- semi-monthly short interest + daily Reg SHO short
volume (no key needed).

Designed as a **daily cron forward archive**: idempotent (already-archived / marked-unavailable
items are skipped, so a re-run costs zero traffic), incremental (regsho resumes from the last
archived day by default), and able to backfill (everything inside the retention window; 403s
outside the window are marked automatically). The Reg SHO CDN keeps only a rolling window
(measured 2026-07: left edge ~2018-09, 403 before that) -- gaps cannot be filled later, so this
line must run continuously. License: FINRA data is usable for internal research only, no
redistribution (the archive directory is gitignored).

Usage:
  uv run python -m scripts.finra_archive --root data                 # cron forward increment (both tracks)
  uv run python -m scripts.finra_archive --root data --backfill      # full backfill within the window
  uv run python -m scripts.finra_archive --root data --track regsho  # one track only
  uv run python -m scripts.finra_archive --root data --export data/warehouse  # sealed snapshot parquet

Storage layout (vendor-verbatim, schema-on-read):
  <root>/raw/finra/regsho/CNMSshvol{yyyymmdd}.txt (+ .unavailable marker)
  <root>/raw/finra/short_interest/consolidated_{settlement}.csv
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path

import requests
from loguru import logger

from quant.data.raw import raw_root
from quant.data.shortdata import finra

#: Conservative probe start for the left edge of the Reg SHO CDN retention window (measured
#: 2026-07: left edge 2018-09-04; 403s outside the window get marked).
BACKFILL_START = date(2018, 9, 1)


def _last_archived_regsho(root: Path) -> date | None:
    files = sorted(finra.regsho_dir(root).glob("CNMSshvol*.txt"))
    if not files:
        return None
    ymd = files[-1].stem.removeprefix("CNMSshvol")
    return date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]))


def run_regsho(root: Path, *, start: date | None, end: date, backfill: bool) -> dict[str, int]:
    if start is None:
        last = _last_archived_regsho(root)
        start = BACKFILL_START if (backfill or last is None) else last + timedelta(days=1)
    plan = finra.plan_regsho_days(root, start, end)
    logger.info("regsho: {} business days to fetch ({} → {})", len(plan), start, end)
    session = requests.Session()
    counts: dict[str, int] = {}
    for day in plan:
        status = finra.archive_regsho_day(root, day, session=session)
        counts[status] = counts.get(status, 0) + 1
    logger.info("regsho done: {}", counts)
    return counts


def run_short_interest(root: Path) -> dict[str, int]:
    session = requests.Session()
    partitions = finra.list_short_interest_partitions(session=session)
    plan = finra.plan_short_interest(root, partitions)
    logger.info(
        "short_interest: vendor has {} partitions ({} → {}), {} to fetch",
        len(partitions),
        partitions[0],
        partitions[-1],
        len(plan),
    )
    counts: dict[str, int] = {}
    for settlement in plan:
        status = finra.archive_short_interest_partition(root, settlement, session=session)
        counts[status] = counts.get(status, 0) + 1
        logger.info("  {} {}", settlement, status)
    logger.info("short_interest done: {}", counts)
    return counts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--root", default=None, help="data root (default: raw_root, the fornax data_lake)"
    )
    ap.add_argument("--track", choices=["regsho", "si", "both"], default="both")
    ap.add_argument(
        "--start", default=None, help="regsho start date YYYY-MM-DD (default: resume incrementally)"
    )
    ap.add_argument("--end", default=None, help="regsho end date (default: today)")
    ap.add_argument(
        "--backfill",
        action="store_true",
        help="regsho: full backfill from the retention-window probe start",
    )
    ap.add_argument(
        "--export", default=None, help="directory to export sealed snapshot parquet files to"
    )
    args = ap.parse_args()

    root = raw_root(args.root)
    if args.track in ("regsho", "both"):
        start = date.fromisoformat(args.start) if args.start else None
        end = date.fromisoformat(args.end) if args.end else date.today()
        run_regsho(root, start=start, end=end, backfill=args.backfill)
    if args.track in ("si", "both"):
        run_short_interest(root)
    if args.export:
        paths = finra.export_warehouse_snapshots(root, args.export)
        for name, p in paths.items():
            logger.info("snapshot {}: {}", name, p)


if __name__ == "__main__":
    main()
