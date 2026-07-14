"""Binance Vision funding-rate archiver — raw zips into a gitignored local root.

Raw-stage puller for the crypto perp funding line (backlog qs-m2w; contract
``config/data_contracts/crypto_funding.yaml``): monthly ``fundingRate`` zips
(2020-01→) plus perp/spot 1d klines (for basis) for the liquidity top ~30
USDT-margined perps, all off the PUBLIC static S3 ``data.binance.vision``
(no auth, no API key, US-IP reachable — unlike the live Binance API, which
451s US IPs). ccxt is NOT used here: it stays an execution-plane opt-in.

Idempotent and resumable: a zip that exists on disk is never re-fetched
(monthly zips are sealed once published); a 404 (month before listing /
after delist) is counted, not an error. Re-running IS the refresh.

Daily ``metrics`` zips (OI + top-trader/taker long-short ratios, 2020-09→)
are supported but opt-in (``--metrics``): they are one zip per symbol-DAY
(~65k requests for the full universe) — pull windows you need.

Usage:
    uv run python scripts/funding_archive.py                       # funding + klines
    uv run python scripts/funding_archive.py --no-klines           # funding only
    uv run python scripts/funding_archive.py --metrics 2024-01-01:2024-03-31
    uv run python scripts/funding_archive.py --root data/funding --end 2026-06
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

from quant.data.funding.binance_vision import (
    FUNDING_UNIVERSE,
    archive_funding,
    archive_klines,
    archive_metrics,
)

DEFAULT_ROOT = Path("data/funding")
DEFAULT_START = "2020-01"


def _http_get(url: str) -> bytes | None:
    """One S3 GET: 404 -> None (pre-listing / delisted), anything else raises."""
    resp = requests.get(url, timeout=60)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.content


def _month_range(start: str, end: str) -> list[str]:
    return [p.strftime("%Y-%m") for p in pd.period_range(start, end, freq="M")]


def _pull(
    label: str,
    symbols: list[str],
    fn: object,
    *,
    workers: int,
    **kwargs: object,
) -> None:
    """Fan symbols out over a thread pool (each worker archives one symbol serially)."""

    def one(sym: str) -> dict[str, int]:
        return fn([sym], getter=_http_get, **kwargs)  # type: ignore[operator]

    total = {"fetched": 0, "missing": 0, "skipped": 0}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for summary in pool.map(one, symbols):
            for k in total:
                total[k] += summary[k]
    print(f"[{label}] {total}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    ap.add_argument("--symbols", nargs="*", default=list(FUNDING_UNIVERSE))
    ap.add_argument("--start", default=DEFAULT_START, help="first month, YYYY-MM")
    ap.add_argument(
        "--end", default=pd.Timestamp.utcnow().strftime("%Y-%m"), help="last month, YYYY-MM"
    )
    ap.add_argument("--no-klines", action="store_true", help="skip perp+spot 1d klines")
    ap.add_argument(
        "--metrics",
        default=None,
        metavar="START:END",
        help="also pull daily metrics zips for an ISO date window (opt-in: one zip per symbol-day)",
    )
    ap.add_argument("--workers", type=int, default=12)
    args = ap.parse_args()

    months = _month_range(args.start, args.end)
    print(f"archiving {len(args.symbols)} symbols x {len(months)} months -> {args.root}")

    _pull(
        "funding",
        args.symbols,
        archive_funding,
        workers=args.workers,
        months=months,
        root=args.root,
    )
    if not args.no_klines:
        for plane in ("um", "spot"):
            _pull(
                f"klines/{plane}",
                args.symbols,
                archive_klines,
                workers=args.workers,
                months=months,
                root=args.root,
                plane=plane,
            )
    if args.metrics:
        start, end = args.metrics.split(":")
        dates = [d.strftime("%Y-%m-%d") for d in pd.date_range(start, end, freq="D")]
        _pull(
            "metrics",
            args.symbols,
            archive_metrics,
            workers=args.workers,
            dates=dates,
            root=args.root,
        )


if __name__ == "__main__":
    main()
