"""Seed / refresh the committed sentiment baseline under ``market_data/sentiment/``.

The sentiment twin of ``scripts.seed_macro_data``: the dataset every agent inherits
from ``main``, read first via ``load_sentiment`` so research only hits the network
for ranges a task needs. Re-running is incremental (head/tail gap only).

Free-tier: the default series is the keyless Alternative.me crypto Fear & Greed
index (daily, 2018->today). Equity/CNN/AAII feeds are paid/gated (catalog stubs)
and are skipped until wired.

    uv run python -m scripts.seed_sentiment_data
    uv run python -m scripts.seed_sentiment_data --start 2018-02-01 CRYPTO_FNG
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime

from quant.data.sentiment.catalog import SERIES
from quant.data.sentiment.ingest import load_sentiment
from quant.data.sentiment.store import SentimentStore

# Only the free, keyless series are seedable today; the rest are paved stubs.
DEFAULT_SERIES = ["CRYPTO_FNG"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("series", nargs="*", default=None, help="series ids (default: free set)")
    parser.add_argument("--start", default="2018-02-01", help="history start (YYYY-MM-DD)")
    parser.add_argument("--root", default="market_data/sentiment", help="CSV store root")
    args = parser.parse_args()

    series = args.series or DEFAULT_SERIES
    unknown = [s for s in series if s not in SERIES]
    if unknown:
        parser.error(f"unknown series: {unknown}; known: {sorted(SERIES)}")

    start = datetime.fromisoformat(args.start).replace(tzinfo=UTC)
    end = datetime.now(tz=UTC)
    store = SentimentStore(root=args.root)

    empty: list[str] = []
    for sid in series:
        df = load_sentiment([sid], start=start, end=end, store=store)
        n = len(df)
        if n == 0:
            empty.append(sid)
            print(f"{sid:16} {n:6d} rows   EMPTY")
            continue
        lo = df["date"].min().date()
        hi = df["date"].max().date()
        print(f"{sid:16} {n:6d} rows  {lo} -> {hi}")

    print(
        f"\n{len(series) - len(empty)} seeded, {len(empty)} empty"
        f"{': ' + ', '.join(empty) if empty else ''}"
    )
    return 1 if empty else 0


if __name__ == "__main__":
    raise SystemExit(main())
