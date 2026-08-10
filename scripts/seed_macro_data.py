"""Seed / refresh the committed macro baseline under ``market_data/macro/``.

This is the macro dataset every agent
inherits from ``main``: research reads it first via ``load_macro`` and only hits
the network for ranges a task actually needs. Re-running is incremental (only the
head/tail gap is fetched). Source is EODHD primary with a free Yahoo fallback.

    uv run python -m scripts.seed_macro_data
    uv run python -m scripts.seed_macro_data --start 2004-01-01 UST10Y VIX
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime

from quant.data.macro.catalog import SERIES
from quant.data.macro.ingest import load_macro
from quant.data.macro.store import MacroStore

# The committed core: full yield curve (term spread / inversion), the fear gauge
# (VIX), the dollar (DXY) and the credit pair (HYG/LQD) for the stress proxy.
DEFAULT_SERIES = [
    "UST3M",
    "UST2Y",
    "UST5Y",
    "UST10Y",
    "UST30Y",
    "VIX",
    "VIX9D",
    "VIX3M",
    "VIX6M",
    "VVIX",  # vol term structure + vol-of-vol (CBOE)
    "DVOL_BTC",
    "DVOL_ETH",  # crypto implied-vol indices (Deribit)
    "BTC",
    "ETH",  # crypto spot refs for VRP / short-variance diagnostics (qs-y1na.7)
    "DXY",
    "HYG",
    "LQD",
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("series", nargs="*", default=None, help="series ids (default: core set)")
    parser.add_argument("--start", default="2004-01-01", help="history start (YYYY-MM-DD)")
    parser.add_argument(
        "--root",
        default="market_data/macro",
        help=(
            "CSV store root (default: %(default)s). A RELATIVE path is anchored at the REPO "
            "ROOT, not at the current directory (qs-e1nu.31), and this script WRITES — so "
            "`--root scratch` seeds <repo>/scratch, which is not gitignored. Pass an absolute "
            "path to seed a store outside the repo."
        ),
    )
    args = parser.parse_args()

    series = args.series or DEFAULT_SERIES
    unknown = [s for s in series if s not in SERIES]
    if unknown:
        parser.error(f"unknown series: {unknown}; known: {sorted(SERIES)}")

    start = datetime.fromisoformat(args.start).replace(tzinfo=UTC)
    end = datetime.now(tz=UTC)
    store = MacroStore(root=args.root)

    empty: list[str] = []
    for sid in series:
        df = load_macro([sid], start=start, end=end, store=store)
        n = len(df)
        if n == 0:
            empty.append(sid)
            print(f"{sid:8} {n:6d} rows   EMPTY")
            continue
        lo = df["date"].min().date()
        hi = df["date"].max().date()
        print(f"{sid:8} {n:6d} rows  {lo} -> {hi}")

    print(
        f"\n{len(series) - len(empty)} seeded, {len(empty)} empty{': ' + ', '.join(empty) if empty else ''}"
    )
    return 1 if empty else 0


if __name__ == "__main__":
    raise SystemExit(main())
