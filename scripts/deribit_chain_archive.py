"""Deribit option-chain snapshot archiver — forward accumulation for qs-cob1.

Raw-stage puller for the crypto options line (spec
``docs/superpowers/specs/2026-07-22-crypto-options-book-design.md`` Phase 1). Two keyless
public calls per currency compose one chain snapshot; it lands verbatim under
``<raw_root>/raw/deribit_options/<ccy>/<YYYY-MM-DD>/<HHMMSS>.parquet``.

**This accumulates FORWARD only.** Deribit's public API serves the current chain, not
history, so depth starts the day this first runs. A real backtest needs a paid vendor
backfill (Tardis / Amberdata / Laevitas) — that remains DATA-BLOCKED and must not be
papered over with a few months of self-collected snapshots.

Each run writes one timestamped snapshot per currency (re-running adds another
observation; nothing is overwritten). Intended cadence: once or a few times a day on
fornax — the venue is reachable from there (verified 2026-07-23).

Usage:
    uv run python scripts/deribit_chain_archive.py                     # BTC + ETH
    uv run python scripts/deribit_chain_archive.py --currencies BTC
    uv run python scripts/deribit_chain_archive.py --dry-run           # fetch, don't write
    uv run python scripts/deribit_chain_archive.py --coverage          # report depth only
"""

from __future__ import annotations

import argparse

from loguru import logger

from quant.data.options.deribit_chain import (
    DeribitOptionChainStore,
    default_root_hint,
    fetch_chain_snapshot,
    write_chain_snapshot,
)

DEFAULT_CURRENCIES = ("BTC", "ETH")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--currencies", nargs="*", default=list(DEFAULT_CURRENCIES))
    parser.add_argument("--root", default=None, help="raw root (default $QUANT_RAW_ROOT / fornax)")
    parser.add_argument("--dry-run", action="store_true", help="fetch and report, write nothing")
    parser.add_argument("--coverage", action="store_true", help="report accumulated depth, exit")
    args = parser.parse_args()

    store = DeribitOptionChainStore(args.root)
    if args.coverage:
        for ccy in args.currencies:
            print(store.coverage(ccy))
        return 0

    print(f"raw root: {args.root or default_root_hint()}")
    failures = 0
    for ccy in args.currencies:
        try:
            df = fetch_chain_snapshot(ccy)
        except Exception as exc:  # network/venue hiccup on one currency must not kill the run
            logger.error("deribit chain {} fetch failed: {!r}", ccy, exc)
            failures += 1
            continue
        if df.empty:
            logger.warning("deribit chain {}: empty — skipped", ccy)
            failures += 1
            continue
        expiries = df["expiry"].nunique()
        if args.dry_run:
            print(f"  {ccy}: {len(df)} contracts, {expiries} expiries (dry-run, not written)")
            continue
        path = write_chain_snapshot(df, currency=ccy, root=args.root)
        print(f"  {ccy}: {len(df)} contracts, {expiries} expiries -> {path}")

    for ccy in args.currencies:
        cov = store.coverage(ccy)
        print(f"  coverage {cov['currency']}: {cov['days']}d ({cov['first']} -> {cov['last']})")
    return 1 if failures == len(args.currencies) else 0


if __name__ == "__main__":
    raise SystemExit(main())
