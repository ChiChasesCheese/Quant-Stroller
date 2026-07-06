"""Repair spinoff-broken adjustment in the committed Yahoo baseline, from EODHD truth.

Yahoo's close is split-adjusted but (for some names) NOT spinoff-adjusted: MO books
the 2007-04-02 Kraft and 2008-03-31 PMI distributions as phantom -22%/-70% crashes
(found by ``quant data-health`` 2026-07-05, confirmed by the EODHD cross-source sweep
2026-07-06). The repair rescales all baseline rows BEFORE each event by
``(1 + r_yahoo) / (1 + r_eodhd)`` — the exact factor that replaces the phantom crash
with the vendor-verified true return — applied to open/high/low/close alike so OHLC
stays internally consistent (volume untouched).

Idempotent by construction: after the repair the stored return equals the EODHD
return, the factor computes to ~1.0, and re-running is a no-op. Incremental
``seed_market_data`` refreshes append post-event rows on the current basis, which the
repair leaves untouched — no seam is reintroduced.

    uv run python -m scripts.fix_spinoff_baseline MO --events 2007-04-02,2008-03-31
    uv run python -m scripts.fix_spinoff_baseline MO --events ... --dry-run
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.sources.eodhd_eod_src import EODHDEODSource
from quant.data.storage.csv_store import CsvBarStore

BASELINE = Path(__file__).resolve().parent.parent / "market_data"
_OHLC = ["open", "high", "low", "close"]


def repair(code: str, events: list[str], *, dry_run: bool = False) -> list[tuple[str, float]]:
    sym = Symbol.parse(f"us.stock.{code}")
    store = CsvBarStore(root=BASELINE)
    bars = store.read_bars(sym, "1d")
    if bars.empty:
        raise SystemExit(f"{code}: no baseline bars")
    truth = EODHDEODSource(adjusted=True).fetch_bars(
        sym, start=bars["ts"].iloc[0].to_pydatetime(), end=datetime.now(tz=UTC)
    )
    y_ret = bars.set_index("ts")["close"].pct_change()
    e_ret = truth.set_index("ts")["close"].pct_change()

    applied: list[tuple[str, float]] = []
    for event in events:
        ts = pd.Timestamp(event, tz="UTC")
        if ts not in y_ret.index or ts not in e_ret.index:
            raise SystemExit(f"{code}: {event} not present in both sources")
        factor = (1.0 + y_ret.loc[ts]) / (1.0 + e_ret.loc[ts])
        applied.append((event, round(float(factor), 6)))
        if abs(factor - 1.0) < 1e-3:
            print(f"{code} {event}: factor {factor:.6f} ~ 1.0 — already repaired, skipping")
            continue
        mask = bars["ts"] < ts
        bars.loc[mask, _OHLC] = bars.loc[mask, _OHLC] * factor
        # recompute the repaired return so a later event's factor stacks correctly
        y_ret = bars.set_index("ts")["close"].pct_change()
        print(
            f"{code} {event}: yahoo {y_ret.loc[ts]:+.4f} (was phantom) <- scaled "
            f"{int(mask.sum())} pre-event rows by {factor:.6f}"
        )
    if not dry_run:
        path = BASELINE / "us" / "stock" / code / "1d" / "bars.csv"
        bars.to_csv(path, index=False)
        print(f"written -> {path}")
    return applied


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("code")
    ap.add_argument("--events", required=True, help="comma-separated event dates (YYYY-MM-DD)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    repair(args.code, [e.strip() for e in args.events.split(",")], dry_run=args.dry_run)


if __name__ == "__main__":
    main()
