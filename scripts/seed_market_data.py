"""Seed / refresh the committed daily market-data baseline under ``market_data/``.

This is the prerequisite dataset every agent inherits from ``main``: agents read it
first via ``load_bars`` and only hit the network for symbols/ranges a task actually
needs. Re-running is incremental (only new trading days are fetched) and every series
is re-audited; a FAIL aborts before anything is written for that symbol.

    uv run python -m scripts.seed_market_data
    uv run python -m scripts.seed_market_data --start 2010-01-01 AAPL MSFT
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime

from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.quality import audit_bars
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.data.storage.csv_store import CsvBarStore

# Core US equity/ETF universe: index + sector ETFs + large caps + bond/gold proxies.
# Enough for cross-sectional factor work (BAB, residual reversal, 52w-high) and
# single-name studies, with real listing dates (no survivorship padding).
DEFAULT_UNIVERSE = [
    "SPY",
    "QQQ",
    "IWM",
    "DIA",
    "XLF",
    "XLE",
    "XLK",
    "XLV",
    "XLI",
    "XLP",
    "XLU",
    "XLY",
    "XLB",
    "AAPL",
    "MSFT",
    "JPM",
    "NVDA",
    "GOOGL",
    "AMZN",
    "META",
    "XOM",
    "JNJ",
    "V",
    "TLT",
    "GLD",
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "codes", nargs="*", default=None, help="US tickers (default: core universe)"
    )
    parser.add_argument("--start", default="2004-01-01", help="history start (YYYY-MM-DD)")
    parser.add_argument("--root", default="market_data", help="CSV store root")
    args = parser.parse_args()

    codes = args.codes or DEFAULT_UNIVERSE
    start = datetime.fromisoformat(args.start).replace(tzinfo=UTC)
    end = datetime.now(tz=UTC)
    store = CsvBarStore(root=args.root)
    source = YahooChartSource()

    clean = 0
    failed: list[str] = []
    for code in codes:
        sym = Symbol.parse(f"us.stock.{code}")
        df = load_bars(sym, start=start, end=end, source=source, store=store)
        report = audit_bars(df, symbol=sym)
        status = report.worst.value.upper()
        print(f"{code:8} {len(df):6d} rows {report.span_years:5.1f}y  {status}")
        if not report.ok:
            failed.append(code)
            print(report.format())
        else:
            clean += 1

    print(f"\n{clean} clean, {len(failed)} failed{': ' + ', '.join(failed) if failed else ''}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
