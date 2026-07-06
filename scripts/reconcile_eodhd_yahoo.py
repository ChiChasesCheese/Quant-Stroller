"""Sweep the committed Yahoo baseline against EODHD — the independent second source.

YFinance/YahooChart are the same upstream, so the data-health cross-source check was
blind to Yahoo's own adjustment bugs (the MO spinoff class). EODHDEODSource is a truly
independent vendor with spinoff-correct adjustment (DATA_SOURCES_REPORT.html §1), so
this sweep is the first reconcile that can actually catch Yahoo pollution across the
whole committed baseline. One EOD credit per symbol — the full ~90-name sweep costs
less than 100 credits.

    uv run python -m scripts.reconcile_eodhd_yahoo             # full baseline
    uv run python -m scripts.reconcile_eodhd_yahoo MO T PM     # specific symbols
    uv run python -m scripts.reconcile_eodhd_yahoo --json out.json
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import requests

from quant.config import settings
from quant.core.symbols import Symbol
from quant.data.health import cross_source_reconcile
from quant.data.sources.eodhd_eod_src import EODHDEODSource
from quant.data.storage.csv_store import CsvBarStore

BASELINE = Path(__file__).resolve().parent.parent / "market_data"


def split_adjust(bars: pd.DataFrame, code: str) -> pd.DataFrame:
    """Bring EODHD's raw as-traded close onto Yahoo's split-adjusted basis.

    EODHD ``close`` is unadjusted (实测 WMT 2024-02-26 3:1 拆股日 close 有 -66% 假崩盘);
    Yahoo ``close`` is split-adjusted. Divide each row by the product of all split
    ratios dated AFTER it (from ``/api/splits``, 1 credit) so the two vendors compare
    apples-to-apples; dividends stay unadjusted in both."""
    resp = requests.get(
        f"https://eodhd.com/api/splits/{code}.US",
        params={"api_token": settings().eodhd_api_key, "fmt": "json", "from": "1990-01-01"},
        timeout=30,
    )
    rows = resp.json() if resp.status_code == 200 else []
    out = bars.copy()
    for r in rows:
        num, _, den = str(r["split"]).partition("/")
        ratio = float(num) / float(den or 1.0)
        out.loc[out["ts"] < pd.Timestamp(r["date"], tz="UTC"), "close"] /= ratio
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("symbols", nargs="*", help="default: every committed us.stock symbol")
    ap.add_argument("--json", type=Path, default=None, help="write full reports here")
    args = ap.parse_args()

    store = CsvBarStore(root=BASELINE)
    source = EODHDEODSource()  # vendor close: same split-adjusted basis as Yahoo's close
    codes = args.symbols or sorted(p.name for p in (BASELINE / "us" / "stock").iterdir())

    reports = {}
    for code in codes:
        sym = Symbol.parse(f"us.stock.{code}")
        yahoo = store.read_bars(sym, "1d")
        if yahoo.empty:
            continue
        eodhd = split_adjust(
            source.fetch_bars(
                sym, start=yahoo["ts"].iloc[0].to_pydatetime(), end=datetime.now(tz=UTC)
            ),
            code,
        )
        rep = cross_source_reconcile(yahoo, eodhd)
        reports[code] = rep
        flag = {"ok": " ", "warn": "~", "fail": "!"}[rep.verdict.value]
        if rep.verdict.value != "ok":
            print(
                f"{flag} {code:6s} {rep.verdict.value:4s} corr={rep.correlation:.4f} "
                f"divergent={rep.n_divergent:3d} {rep.divergent_dates[:4]} — {rep.message}"
            )

    counts = {
        v: sum(1 for r in reports.values() if r.verdict.value == v) for v in ("ok", "warn", "fail")
    }
    print(f"\nswept {len(reports)} symbols vs EODHD: {counts}")
    if args.json:
        args.json.write_text(
            json.dumps({k: asdict(r) for k, r in reports.items()}, default=str, indent=1)
        )
        print(f"full reports -> {args.json}")


if __name__ == "__main__":
    main()
