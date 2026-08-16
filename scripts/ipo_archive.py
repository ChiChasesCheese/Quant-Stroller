"""US IPO archiver — listing calendar + post-listing bars → gitignored parquet, local only.

Two passes, both resumable and idempotent:

1. **calendar** — ``quant.data.ipo.StockAnalysisIPOSource`` per year (2019→now) into
   ``IPOCalendarStore`` (dedup on symbol x ipo_date). Delisted issuers included; that is
   the whole point of the axis.
2. **bars** — for every non-SPAC listing, the post-listing daily history from
   ``quant.data.sources.StockAnalysisSource`` (the one US vendor here that still serves
   delisted tickers) into one long-format parquet ``ipo_bars.parquet``. Symbols already
   stored are skipped, so an interrupted run resumes where it stopped.

The run writes a **receipt** (``ipo_archive_receipt.json``) recording, per year: listings
seen, SPACs classified out, bars fetched, tickers the vendor redirects to a successor
(merged/renamed), and tickers with no history. Those counts are the survivorship audit —
they are what a reader needs to judge how complete the cohort is, so they are archived
next to the data instead of being printed and lost.

Usage:
    uv run python scripts/ipo_archive.py                     # calendar + bars, 2019→now
    uv run python scripts/ipo_archive.py --calendar-only
    uv run python scripts/ipo_archive.py --start 2023 --end 2024 --sleep 0.5
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from quant.config import PROJECT_ROOT
from quant.core.symbols import Symbol
from quant.data.ipo.base import is_spac
from quant.data.ipo.source import FIRST_YEAR, StockAnalysisIPOSource
from quant.data.ipo.store import IPOCalendarStore
from quant.data.sources.stockanalysis_src import StockAnalysisSource, SymbolRedirectedError

BARS_COLS = ["symbol", "ts", "open", "high", "low", "close", "volume"]

#: How much post-listing history to keep per name. A one-month study needs ~21 bars; 400
#: calendar days leaves room for the 90/180-day lock-up window and for a slower follow-up
#: without a second archiving pass.
_HORIZON_DAYS = 400


def archive_calendar(store: IPOCalendarStore, years: list[int], sleep: float) -> dict[int, int]:
    src = StockAnalysisIPOSource()
    seen: dict[int, int] = {}
    for year in years:
        frame = src.fetch_year(year)
        store.write(frame)
        seen[year] = len(frame)
        print(f"  {year}: {len(frame):4d} listings")
        time.sleep(sleep)
    return seen


def archive_bars(records: pd.DataFrame, path: Path, sleep: float, timeout: float) -> dict[str, Any]:
    """Fetch post-listing bars for every record not already stored. Returns the receipt."""
    src = StockAnalysisSource(timeout=timeout, adjusted=True)
    stored: set[str] = set()
    frames: list[pd.DataFrame] = []
    if path.exists():
        existing = pd.read_parquet(path)
        stored = set(existing["symbol"].unique())
        frames.append(existing)

    stats: dict[str, Any] = {
        "requested": 0,
        "fetched": 0,
        "skipped_cached": 0,
        "redirected": [],
        "empty": [],
        "errors": [],
    }
    todo = records[~records["symbol"].isin(stored)]
    stats["skipped_cached"] = int(len(records) - len(todo))
    for n, row in enumerate(todo.itertuples(index=False), start=1):
        stats["requested"] += 1
        start = pd.Timestamp(row.ipo_date).to_pydatetime()
        end = (pd.Timestamp(row.ipo_date) + pd.Timedelta(days=_HORIZON_DAYS)).to_pydatetime()
        try:
            bars = src.fetch_bars(Symbol("us", "stock", row.symbol), start=start, end=end)
        except SymbolRedirectedError as exc:
            stats["redirected"].append({"symbol": row.symbol, "to": exc.destination})
            continue
        except Exception as exc:
            stats["errors"].append({"symbol": row.symbol, "error": f"{type(exc).__name__}: {exc}"})
            continue
        finally:
            time.sleep(sleep)
        if bars.empty:
            stats["empty"].append(row.symbol)
            continue
        bars = bars.assign(symbol=row.symbol)
        frames.append(bars[BARS_COLS])
        stats["fetched"] += 1
        if n % 50 == 0:
            print(f"    …{n}/{len(todo)} fetched={stats['fetched']}")
            _flush(frames, path)
    _flush(frames, path)
    return stats


def _flush(frames: list[pd.DataFrame], path: Path) -> None:
    if not frames:
        return
    out = (
        pd.concat(frames, ignore_index=True)
        .drop_duplicates(subset=["symbol", "ts"], keep="last")
        .sort_values(["symbol", "ts"])
        .reset_index(drop=True)
    )
    out.to_parquet(path, index=False)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=PROJECT_ROOT / "data" / "ipo")
    ap.add_argument("--start", type=int, default=FIRST_YEAR)
    ap.add_argument("--end", type=int, default=datetime.now(UTC).year)
    ap.add_argument("--sleep", type=float, default=0.35, help="pause between vendor requests")
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--calendar-only", action="store_true")
    ap.add_argument(
        "--include-spacs",
        action="store_true",
        help="also fetch bars for blank-check shells (default: calendar only for them)",
    )
    args = ap.parse_args()

    store = IPOCalendarStore(root=args.root)
    years = list(range(max(args.start, FIRST_YEAR), args.end + 1))
    print(f"IPO calendar {years[0]}→{years[-1]} → {store.path}")
    per_year = archive_calendar(store, years, args.sleep)

    records = store.read()
    spac = is_spac(records["company"], records["offer_price"])
    print(f"stored {len(records)} listings; {int(spac.sum())} classified as blank-check (SPAC)")

    receipt: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "years": per_year,
        "listings_total": len(records),
        "spac_total": int(spac.sum()),
        "spac_by_year": {
            str(y): int(v)
            for y, v in spac.groupby(records["ipo_date"].dt.year).sum().to_dict().items()
        },
    }
    if not args.calendar_only:
        wanted = records if args.include_spacs else records[~spac]
        print(f"bars for {len(wanted)} listings → {args.root / 'ipo_bars.parquet'}")
        receipt["bars"] = archive_bars(
            wanted.sort_values("ipo_date"), args.root / "ipo_bars.parquet", args.sleep, args.timeout
        )
        bars_stats = receipt["bars"]
        print(
            f"  fetched={bars_stats['fetched']} cached={bars_stats['skipped_cached']} "
            f"redirected={len(bars_stats['redirected'])} empty={len(bars_stats['empty'])} "
            f"errors={len(bars_stats['errors'])}"
        )

    receipt_path = args.root / "ipo_archive_receipt.json"
    receipt_path.write_text(json.dumps(receipt, indent=1, default=str))
    print(f"receipt → {receipt_path}")


if __name__ == "__main__":
    main()
