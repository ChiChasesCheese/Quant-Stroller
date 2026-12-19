"""Google Trends snapshot archiver — as-of interest snapshots, local only.

Pulls interest-over-time for a basket of concept keywords via pytrends ([trends]
extra) and appends a snapshot tagged with today's pull date into the as-of store
(contract ``config/data_contracts/us_search_trends.yaml``). Signal #3 of the top-escape
(bull-top) family.

Trends re-normalizes on every pull, so the value is honest only as-of the pull
day: this script is meant to run on a schedule and accrete FORWARD history. It
never overwrites a prior day's snapshot (TrendStore dedups on keyword x date x
as_of). Google rate-limits datacenter IPs (429) — run from a residential/proxied
path. NEVER commit the pulled data.

Usage:
    uv sync --extra trends
    uv run python scripts/trends_archive.py --keywords HBM 存储 光互联
    uv run python scripts/trends_archive.py --keywords AI --timeframe "today 5-y"
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.config import PROJECT_ROOT
from quant.data.trends.source import PytrendsSource
from quant.data.trends.store import TrendStore


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=PROJECT_ROOT / "data" / "trends")
    ap.add_argument("--keywords", nargs="+", required=True, help="concept keywords (<=5 per pull)")
    ap.add_argument("--timeframe", default="today 5-y")
    args = ap.parse_args()

    as_of = pd.Timestamp(datetime.now(UTC).date(), tz="UTC")
    src = PytrendsSource()
    store = TrendStore(root=args.root)
    records = src.fetch(args.keywords, as_of, timeframe=args.timeframe)
    n = store.write(records)
    print(
        f"as_of {as_of.date()}: pulled {len(records)} rows for {args.keywords}, {n} merged; "
        f"store latest as_of {store.latest_as_of()}"
    )


if __name__ == "__main__":
    main()
