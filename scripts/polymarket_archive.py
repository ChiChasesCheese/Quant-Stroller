"""Polymarket L0 archiver -- Gamma metadata + CLOB prices into the data lake (vendor-verbatim).

Layer contract (same as ``scripts/eodhd_archive.py``): writes only the **L0 / raw zone**, vendor
fields untouched; L1 canonical bars are derived by ``quant.data.polymarket`` (source/lake).

User decision (2026-07-09): no resident/WS recording -- this script is a REST archive that
**runs once per round**; primary data = the official free 12h/daily granularity. Fetch contract
(measured first-hand): for resolved markets prices-history accepts only ``interval=max``, and only
active markets can fetch fine granularity by window -> resolved markets are **frozen permanently**
after the first pull, active markets are re-pulled and merged each round (forward accumulation).

Usage (local or fornax):
  python -m scripts.polymarket_archive --tiers markets,prices --min-volume 10000
root resolution: --root > $QUANT_RAW_ROOT > ~/workspace/zc/data_lake (same as quant.data.raw.raw_root).
Storage layout:
  <root>/raw/polymarket/markets.parquet          full market snapshot (overwritten each round)
  <root>/raw/polymarket/prices/<token_id>.parquet  [ts, price] (YES token)
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from loguru import logger

from quant.data.polymarket.api import fetch_markets_by_volume, fetch_price_history
from quant.data.raw import raw_root


@dataclass(frozen=True)
class PullTask:
    token_id: str
    slug: str
    resolved: bool


def plan_price_pulls(markets: pd.DataFrame, archived: set[str]) -> list[PullTask]:
    """Resolved and already archived -> frozen, skip; active -> re-pull every round; resolved but
    missing -> pull once."""
    tasks: list[PullTask] = []
    for _, m in markets.iterrows():
        tok, closed = str(m["token_id_yes"]), bool(m["closed"])
        if closed and tok in archived:
            continue
        tasks.append(PullTask(tok, str(m["slug"]), closed))
    return tasks


def archive_markets(root: Path, *, closed: bool, min_volume: float) -> pd.DataFrame:
    """Snapshot of markets with volume >= min_volume (cursor step-down works around the offset
    cap), merged across passes (dedup on condition_id, the newer row wins -- resolved status
    gets updated)."""
    df = fetch_markets_by_volume(closed=closed, min_volume=min_volume)
    logger.info("markets tier fetched: {} rows (closed={})", len(df), closed)
    out = root / "raw" / "polymarket" / "markets.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        old = pd.read_parquet(out)
        df = (
            pd.concat([old, df])
            .drop_duplicates(subset=["condition_id"], keep="last")
            .reset_index(drop=True)
        )
    df.to_parquet(out)
    logger.info("markets tier: {} rows (merged) -> {}", len(df), out)
    return df


def archive_prices(root: Path, markets: pd.DataFrame, min_volume: float) -> None:
    pdir = root / "raw" / "polymarket" / "prices"
    pdir.mkdir(parents=True, exist_ok=True)
    archived = {p.stem for p in pdir.glob("*.parquet")}
    liquid = markets[markets["volume"].fillna(0) >= min_volume]
    tasks = plan_price_pulls(liquid, archived)
    logger.info("prices tier: {} pulls ({} frozen skipped)", len(tasks), len(liquid) - len(tasks))
    for i, t in enumerate(tasks):
        # Both states take the full 12h history (the primary granularity the user chose). Fine
        # fidelity under interval=max returns only the last ~30 days; accumulating fine data
        # forward is a later ticket (backlog data.md), not this round.
        px = fetch_price_history(t.token_id, fidelity_minutes=720)
        f = pdir / f"{t.token_id}.parquet"
        if (
            f.exists() and not t.resolved
        ):  # active: merge the window and dedup, accumulating forward
            px = (
                pd.concat([pd.read_parquet(f), px])
                .drop_duplicates(subset=["ts"])
                .sort_values("ts")
                .reset_index(drop=True)
            )
        if not px.empty:
            px.to_parquet(f)
        if (i + 1) % 100 == 0:
            logger.info("prices tier: {}/{} done", i + 1, len(tasks))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=None)
    ap.add_argument("--tiers", default="markets,prices")
    ap.add_argument("--min-volume", type=float, default=10_000.0)
    ap.add_argument(
        "--closed",
        choices=["all", "true", "false"],
        default="all",
        help="markets tier filter: true = resolved only (Phase 0 research material), false = active only, all = both passes",
    )
    args = ap.parse_args()
    root = raw_root(args.root)
    passes = [True, False] if args.closed == "all" else [args.closed == "true"]
    if "markets" in args.tiers:
        for c in passes:
            markets = archive_markets(root, closed=c, min_volume=args.min_volume)
    else:
        markets = pd.read_parquet(root / "raw" / "polymarket" / "markets.parquet")
    if args.closed != "all":
        markets = markets[markets["closed"] == passes[0]]
    if "prices" in args.tiers:
        archive_prices(root, markets, args.min_volume)


if __name__ == "__main__":
    main()
