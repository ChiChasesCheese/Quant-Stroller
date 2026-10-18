"""Alpaca SIP 1-minute archiver — event-driven fill of ``us.intraday_1m_alpaca``.

Input is a CSV of the (session date, EODHD code) pairs a study needs (columns ``date,code``);
each date's tickers are fetched in multi-symbol pages with ``asof=<date>`` and written to
``<raw_root>/raw/alpaca/bars_1m/US/<yyyy>/<date>.parquet``. Idempotent: pairs already listed
in a day's ``.requested.json`` are skipped, so re-running resumes. Keys come from Settings
(``ALPACA_API_KEY`` / ``ALPACA_API_SECRET``, the fornax repo ``.env``). Pass ``--asof-csv``
(``code,asof`` = each code's last EODHD bar) so renamed / Q-suffixed names resolve.

Usage (on fornax)::

    uv run python scripts/alpaca_archive.py --pairs pairs.csv
    uv run python scripts/alpaca_archive.py --pairs pairs.csv --start 2016-01-01 --per-minute 150
"""

from __future__ import annotations

import argparse
import time
from collections import defaultdict
from datetime import date
from pathlib import Path

import pandas as pd

from quant.config import settings
from quant.data.alpaca_bars import archive_symbol_days, requests_getter


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pairs", type=Path, required=True, help="CSV with columns date,code")
    ap.add_argument("--start", default="2016-01-04")
    ap.add_argument("--end", default=None)
    ap.add_argument("--per-minute", type=int, default=190)
    ap.add_argument("--workers", type=int, default=4, help="session dates fetched concurrently")
    ap.add_argument("--root", default=None, help="raw root override (default QUANT_RAW_ROOT)")
    ap.add_argument(
        "--asof-csv",
        type=Path,
        default=None,
        help="CSV code,asof: the date each EODHD code was the live ticker (its last bar)",
    )
    a = ap.parse_args()

    s = settings()
    if not s.alpaca_api_key or not s.alpaca_api_secret:
        raise SystemExit("ALPACA_API_KEY / ALPACA_API_SECRET not configured")
    pairs = pd.read_csv(a.pairs, dtype={"code": str})
    pairs["date"] = pd.to_datetime(pairs["date"]).dt.date
    pairs = pairs[pairs["date"] >= pd.Timestamp(a.start).date()]
    if a.end:
        pairs = pairs[pairs["date"] <= pd.Timestamp(a.end).date()]
    wanted: dict[date, list[str]] = defaultdict(list)
    for d, c in zip(pairs["date"], pairs["code"], strict=True):
        wanted[d].append(c)
    asof: dict[str, date] | None = None
    if a.asof_csv is not None:
        m = pd.read_csv(a.asof_csv, dtype={"code": str})
        asof = dict(zip(m["code"], pd.to_datetime(m["asof"]).dt.date, strict=True))
    getter = requests_getter(s.alpaca_api_key, s.alpaca_api_secret, per_minute=a.per_minute)
    days = sorted(wanted)
    print(f"{len(pairs)} pairs over {len(days)} session dates")
    total = {"days_written": 0, "codes_fetched": 0, "codes_empty": 0, "codes_skipped": 0}
    t0 = time.monotonic()
    for i in range(0, len(days), 50):
        chunk = {d: wanted[d] for d in days[i : i + 50]}
        st = archive_symbol_days(chunk, getter=getter, root=a.root, asof=asof, workers=a.workers)
        for k in total:
            total[k] += st[k]
        print(
            f"[{i + len(chunk)}/{len(days)}] {days[i + len(chunk) - 1]} {total} "
            f"{time.monotonic() - t0:.0f}s",
            flush=True,
        )
    print("done", total)


if __name__ == "__main__":
    main()
