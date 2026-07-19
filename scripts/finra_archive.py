"""FINRA 空头双轨归档器 — 半月频 short interest + 日度 Reg SHO short volume(免 key)。

设计为**每日 cron 前向归档**:幂等(已归档/已标记不可得即跳过,重跑零流量)、增量
(regsho 缺省从最后一个归档日续跑)、可 backfill(保留窗内全部;窗外 403 自动标记)。
Reg SHO CDN 只保留滚动窗(实测 2026-07:左缘 ~2018-09,更早 403)—— 断档不可补,
所以这条线必须常态运行。License:FINRA 数据内部研究可用,禁止再分发(归档目录 gitignored)。

用法:
  uv run python -m scripts.finra_archive --root data                 # cron 前向增量(双轨)
  uv run python -m scripts.finra_archive --root data --backfill      # 保留窗内全量回填
  uv run python -m scripts.finra_archive --root data --track regsho  # 只跑一轨
  uv run python -m scripts.finra_archive --root data --export data/warehouse  # 封印快照 parquet

存储布局(vendor-verbatim,schema-on-read):
  <root>/raw/finra/regsho/CNMSshvol{yyyymmdd}.txt(+ .unavailable 标记)
  <root>/raw/finra/short_interest/consolidated_{settlement}.csv
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path

import requests
from loguru import logger

from quant.data.raw import raw_root
from quant.data.shortdata import finra

#: Reg SHO CDN 保留窗左缘的保守探测起点(实测 2026-07 窗口左缘 2018-09-04;窗外 403 会被标记)。
BACKFILL_START = date(2018, 9, 1)


def _last_archived_regsho(root: Path) -> date | None:
    files = sorted(finra.regsho_dir(root).glob("CNMSshvol*.txt"))
    if not files:
        return None
    ymd = files[-1].stem.removeprefix("CNMSshvol")
    return date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]))


def run_regsho(root: Path, *, start: date | None, end: date, backfill: bool) -> dict[str, int]:
    if start is None:
        last = _last_archived_regsho(root)
        start = BACKFILL_START if (backfill or last is None) else last + timedelta(days=1)
    plan = finra.plan_regsho_days(root, start, end)
    logger.info("regsho: {} 个待抓工作日({} → {})", len(plan), start, end)
    session = requests.Session()
    counts: dict[str, int] = {}
    for day in plan:
        status = finra.archive_regsho_day(root, day, session=session)
        counts[status] = counts.get(status, 0) + 1
    logger.info("regsho done: {}", counts)
    return counts


def run_short_interest(root: Path) -> dict[str, int]:
    session = requests.Session()
    partitions = finra.list_short_interest_partitions(session=session)
    plan = finra.plan_short_interest(root, partitions)
    logger.info(
        "short_interest: vendor {} 个分区({} → {}),待抓 {}",
        len(partitions),
        partitions[0],
        partitions[-1],
        len(plan),
    )
    counts: dict[str, int] = {}
    for settlement in plan:
        status = finra.archive_short_interest_partition(root, settlement, session=session)
        counts[status] = counts.get(status, 0) + 1
        logger.info("  {} {}", settlement, status)
    logger.info("short_interest done: {}", counts)
    return counts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=None, help="数据根(缺省 raw_root:fornax data_lake)")
    ap.add_argument("--track", choices=["regsho", "si", "both"], default="both")
    ap.add_argument("--start", default=None, help="regsho 起始日 YYYY-MM-DD(缺省增量续跑)")
    ap.add_argument("--end", default=None, help="regsho 截止日(缺省今天)")
    ap.add_argument("--backfill", action="store_true", help="regsho 从保留窗探测起点全量回填")
    ap.add_argument("--export", default=None, help="导出封印快照 parquet 的目录")
    args = ap.parse_args()

    root = raw_root(args.root)
    if args.track in ("regsho", "both"):
        start = date.fromisoformat(args.start) if args.start else None
        end = date.fromisoformat(args.end) if args.end else date.today()
        run_regsho(root, start=start, end=end, backfill=args.backfill)
    if args.track in ("si", "both"):
        run_short_interest(root)
    if args.export:
        paths = finra.export_warehouse_snapshots(root, args.export)
        for name, p in paths.items():
            logger.info("snapshot {}: {}", name, p)


if __name__ == "__main__":
    main()
