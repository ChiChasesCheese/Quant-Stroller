"""Polymarket L0 归档器 — Gamma 元数据 + CLOB 价格进 data lake(vendor-verbatim)。

层契约(同 ``scripts/eodhd_archive.py``):只写 **L0 / raw zone**,vendor 字段原样;
L1 canonical bars 由 ``quant.data.polymarket``(source/lake)推导。

用户裁定(2026-07-09):不搞常驻/WS 录制——本脚本是**每轮跑一次**的 REST 归档,
主数据 = 官方免费 12h/日粒度。取数契约(一手实测):resolved 市场 prices-history
只认 ``interval=max``,active 市场才能按窗取细粒度 → resolved 首拉后**永久冻结**,
active 每轮重拉合并(前向累积)。

用法(本地或 fornax):
  python -m scripts.polymarket_archive --tiers markets,prices --min-volume 10000
root 解析:--root > $QUANT_RAW_ROOT > ~/workspace/zc/data_lake(同 quant.data.raw.raw_root)。
存储布局:
  <root>/raw/polymarket/markets.parquet          全量市场快照(每轮刷新覆盖)
  <root>/raw/polymarket/prices/<token_id>.parquet  [ts, price](YES token)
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
    """resolved 且已归档 → 冻结跳过;active → 每轮重拉;resolved 缺失 → 拉一次。"""
    tasks: list[PullTask] = []
    for _, m in markets.iterrows():
        tok, closed = str(m["token_id_yes"]), bool(m["closed"])
        if closed and tok in archived:
            continue
        tasks.append(PullTask(tok, str(m["slug"]), closed))
    return tasks


def archive_markets(root: Path, *, closed: bool, min_volume: float) -> pd.DataFrame:
    """volume ≥ min_volume 的市场快照(游标降档绕 offset 上限),跨 pass 合并
    (condition_id 去重、新行胜出——resolved 状态会更新)。"""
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
        # 两态都取 12h 全史(用户裁定的主路粒度)。细 fidelity 在 interval=max 下只回
        # 最近 ~30 天窗,细数据前向累积属后置票(backlog data.md),不在本轮。
        px = fetch_price_history(t.token_id, fidelity_minutes=720)
        f = pdir / f"{t.token_id}.parquet"
        if f.exists() and not t.resolved:  # active:窗口合并去重,前向累积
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
        help="markets 层过滤:true=只 resolved(Phase 0 研究物料),false=只 active,all=两遍",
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
