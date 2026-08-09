"""Bulk-fetch HistData FX quotes into the raw archive, and derive 1-minute quote bars.

Writes under the canonical raw contract (``raw/<vendor>/…``, ADR-0002)::

    <lake>/raw/histdata/<PAIR>/tick/<YYYY>-<MM>.parquet   ts, bid_px, ask_px  (+sz NaN)
    <lake>/raw/histdata/<PAIR>/m1q/<YYYY>-<MM>.parquet    1-min quote bars + spread stats

The ``m1q`` derivative is materialized (not schema-on-read) for one reason: every research
frequency above a minute is a cheap re-aggregation of it, while re-reading ~20M ticks per
pair-year is not. Raw tick is kept as the SoT so any derived choice stays re-derivable.

Resumable: a month whose outputs both exist is skipped, so this can be interrupted and
relaunched. Months the vendor does not publish are recorded in ``_missing.json`` rather
than retried forever.

Usage (fornax)::

    python research/fx_replay/fetch_histdata.py --start-year 2007 --workers 4
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from quant.data.fx import fx_tradeable_universe
from quant.data.tick.histdata import HistDataQuoteSource, default_root
from quant.data.tick.quotes import quote_bars


def month_iter(start_year: int, end: pd.Timestamp) -> list[tuple[int, int]]:
    periods = pd.period_range(f"{start_year}-01", end.to_period("M"), freq="M")
    return [(int(p.year), int(p.month)) for p in periods]


def do_month(src: HistDataQuoteSource, root: Path, pair: str, year: int, month: int) -> str:
    tick_path = root / pair / "tick" / f"{year:04d}-{month:02d}.parquet"
    bar_path = root / pair / "m1q" / f"{year:04d}-{month:02d}.parquet"
    if tick_path.is_file() and bar_path.is_file():
        return "skip"
    src.root = root  # tick cache IS the raw archive — one copy, not two
    ticks = src.load_month(pair, "tick", year, month)
    if ticks.empty:
        return "empty"
    bars = quote_bars(ticks, "1min")
    bar_path.parent.mkdir(parents=True, exist_ok=True)
    bars.to_parquet(bar_path, index=False)
    return f"ok n={len(ticks)} bars={len(bars)}"


def repair_month(root: Path, pair: str, year: int, month: int) -> str:
    """Re-normalize an already-stored month whose bid/ask columns were written reversed.

    The archive is the SoT, so a defect that got past the parser has to be fixed *in* it,
    not compensated for downstream. The swap is deterministic and self-checking: after it,
    ask > bid on essentially every row, which is exactly the condition that identified the
    defect in the first place."""
    tick_path = root / pair / "tick" / f"{year:04d}-{month:02d}.parquet"
    if not tick_path.is_file():
        return "absent"
    ticks = pd.read_parquet(tick_path)
    if ticks.empty:
        return "empty"
    crossed = float((ticks["ask_px"] < ticks["bid_px"]).mean())
    if crossed <= 0.90:
        return "clean"
    ticks = ticks.rename(columns={"bid_px": "ask_px", "ask_px": "bid_px"})
    ticks = ticks.loc[:, ["ts", "bid_px", "bid_sz", "ask_px", "ask_sz"]]
    ticks.to_parquet(tick_path, index=False)
    bar_path = root / pair / "m1q" / f"{year:04d}-{month:02d}.parquet"
    bar_path.parent.mkdir(parents=True, exist_ok=True)
    quote_bars(ticks, "1min").to_parquet(bar_path, index=False)
    return f"REPAIRED crossed={crossed:.3f} n={len(ticks)}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="", help="archive root; default = data layer's")
    ap.add_argument("--start-year", type=int, default=2007)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--pairs", default="")
    ap.add_argument("--repair", action="store_true", help="normalize stored swapped months")
    args = ap.parse_args()

    root = Path(args.root) if args.root else default_root()
    root.mkdir(parents=True, exist_ok=True)
    pairs = args.pairs.split(",") if args.pairs else fx_tradeable_universe("g10_major")
    if args.repair:
        fixed = 0
        for pair in pairs:
            for f in sorted((root / pair / "tick").glob("*.parquet")):
                y, m = int(f.stem[:4]), int(f.stem[5:7])
                status = repair_month(root, pair, y, m)
                if status.startswith("REPAIRED"):
                    fixed += 1
                    print(f"{pair} {f.stem} {status}", flush=True)
        print(f"repair done: {fixed} months normalized")
        return 0
    months = month_iter(args.start_year, pd.Timestamp.utcnow() - pd.DateOffset(months=1))
    # Chronological, pairs interleaved: an interrupted run then leaves a COMPLETE
    # cross-sectional panel for the years it reached, rather than one finished pair.
    jobs = [(p, y, m) for (y, m) in months for p in pairs]
    print(f"{len(pairs)} pairs x {len(months)} months = {len(jobs)} jobs -> {root}", flush=True)

    missing: dict[str, list[str]] = {}
    done = 0
    src = HistDataQuoteSource(root, allow_download=True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(do_month, src, root, p, y, m): (p, y, m) for p, y, m in jobs}
        for fut in as_completed(futs):
            pair, year, month = futs[fut]
            done += 1
            try:
                status = fut.result()
            except Exception as exc:
                status = f"FAIL {type(exc).__name__}: {exc}"
                missing.setdefault(pair, []).append(f"{year}-{month:02d}")
                if done < 20:
                    traceback.print_exc()
            if status != "skip":
                print(f"[{done}/{len(jobs)}] {pair} {year}-{month:02d} {status}", flush=True)
    (root / "_missing.json").write_text(json.dumps(missing, indent=1))
    print("done; missing months per pair:", {k: len(v) for k, v in missing.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
