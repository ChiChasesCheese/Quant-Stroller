"""SEC Form 4 quarterly-dataset archiver — raw zips + normalized parquet, local only.

Downloads the SEC "Insider Transactions Data Sets" quarterly zips
(https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/,
~13 MB/quarter, 2006q1→) into a gitignored raw directory, then normalizes Form
4 / 4/A non-derivative transactions through ``quant.data.insider`` into one
parquet store (contract ``config/data_contracts/us_insider_form4.yaml``).

Resumable and idempotent: a zip already on disk is never re-downloaded (delete
it to force), and ``InsiderStore.write`` dedups on the natural event key so
re-running is the refresh. Requests carry a User-Agent identifying the caller
and pause between quarters — far below SEC's 10 req/s ceiling. NEVER commit
the downloaded data.

Usage:
    uv run python scripts/form4_archive.py                     # baseline-universe tickers, 2006q1→now
    uv run python scripts/form4_archive.py --start 2014q1 --end 2025q4
    uv run python scripts/form4_archive.py --all-tickers       # no universe filter (bigger parquet)
"""

from __future__ import annotations

import argparse
import time
from datetime import UTC, datetime
from pathlib import Path

import requests
import yaml

from quant.config import PROJECT_ROOT
from quant.data.insider.source import _ZIP_URL, SecForm4Source, parse_form345_zip
from quant.data.insider.store import InsiderStore


def quarter_range(start: str, end: str) -> list[str]:
    """Inclusive list of quarter tags: quarter_range("2019q3", "2020q2")."""
    sy, sq = int(start[:4]), int(start[5])
    ey, eq = int(end[:4]), int(end[5])
    out: list[str] = []
    y, q = sy, sq
    while (y, q) <= (ey, eq):
        out.append(f"{y}q{q}")
        q += 1
        if q == 5:
            y, q = y + 1, 1
    return out


def _current_quarter() -> str:
    now = datetime.now(UTC)
    return f"{now.year}q{(now.month - 1) // 3 + 1}"


def _baseline_tickers() -> list[str]:
    spec = yaml.safe_load((PROJECT_ROOT / "config" / "baseline_universe.yaml").read_text())
    return [str(row["code"]) for row in spec["universe"]]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=PROJECT_ROOT / "data" / "insider")
    ap.add_argument("--start", default="2006q1")
    ap.add_argument("--end", default=_current_quarter())
    ap.add_argument(
        "--all-tickers",
        action="store_true",
        help="keep every issuer (default: filter to config/baseline_universe.yaml)",
    )
    ap.add_argument("--user-agent", default="quant-research chizhang2048@gmail.com")
    args = ap.parse_args()

    tickers = None if args.all_tickers else _baseline_tickers()
    src = SecForm4Source(user_agent=args.user_agent)
    store = InsiderStore(root=args.root)
    zip_dir = args.root / "raw_zips"
    zip_dir.mkdir(parents=True, exist_ok=True)

    total = 0
    for quarter in quarter_range(args.start, args.end):
        zpath = zip_dir / f"{quarter}_form345.zip"
        if not zpath.exists():
            url = _ZIP_URL.format(quarter=quarter)
            resp = requests.get(url, headers={"User-Agent": src.user_agent}, timeout=src.timeout)
            if resp.status_code == 404:  # quarter not published yet
                print(f"{quarter}: not published (404), skipping")
                continue
            resp.raise_for_status()
            zpath.write_bytes(resp.content)
            time.sleep(0.2)  # politeness between quarters
        records = parse_form345_zip(zpath.read_bytes(), tickers=tickers)
        n = store.write(records)
        total += len(records)
        print(f"{quarter}: {len(records)} rows parsed, {n} merged")
    stored = store.read()
    print(
        f"done: {total} rows parsed this run; store now {len(stored)} rows, "
        f"{stored['ticker'].nunique() if len(stored) else 0} tickers, "
        f"latest filing {store.latest_filing()}"
    )


if __name__ == "__main__":
    main()
