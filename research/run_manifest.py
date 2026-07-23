"""run_manifest — 策略清单执行器(consumer)。

读 research.strategies.REGISTRY(producer 声明的策略)→ 按 market 分组 → 每 market 加载面板一次 →
按闸 horizon 分组过 quant.experiment.screen.screen_pool → ledger。与定义分离:本脚本只执行,不声明。

**增量/幂等**:screen_pool 靠 ledger exp_id 跳过已跑,所以 producer append 新策略后重跑只做新的。
诚实 DSR:每个 market 的整份 registry 是一个 campaign,external_search = 2x(该 market 策略数)钉住
全 campaign 计费(方向搜索 x2),不因分组或 --limit 减免。

用法(本地 US):
  QUANT_DATA_CACHE=/path/.baseline_cache uv run python research/run_manifest.py --market us.stock
fornax 异步(tmux,A股战场——数据修好后):
  scripts/fornax 或 tmux new -d -s manifest "... python research/run_manifest.py --market cn.stock \
    --ledger-root research/logs/manifest_led > research/logs/manifest.log 2>&1"

exp_id = mf_<market_short>_<def.id>(与 library_battery 的 tabat_ 空间隔离)。
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # make `research.strategies` importable when run as a script

from quant.experiment.screen import FactorRecipe, ScreenResult, screen_pool  # noqa: E402
from research.strategies import REGISTRY, FactorDef  # noqa: E402


def load_panels(market: str, start: str, cn_universe: str) -> dict[str, pd.DataFrame]:
    if market == "cn.stock":
        from quant.data.panel import ohlcv_panels

        since = datetime.fromisoformat(start).replace(tzinfo=UTC)
        return ohlcv_panels("cn.stock", since, datetime.now(tz=UTC), cn_universe=cn_universe)
    from quant.data.baseline import load_us_stock_panels

    return load_us_stock_panels()


def _recipe(d: FactorDef) -> FactorRecipe:
    return FactorRecipe(
        id=d.id, name=d.id, family=d.family, compute=d.compute, source="run_manifest"
    )


def run_market(
    market: str,
    defs: list[FactorDef],
    *,
    ledger_root: Path,
    vault_root: Path | None,
    start: str,
    cn_universe: str,
    ic_threshold: float,
) -> list[ScreenResult]:
    """Drain one market's registry through screen_pool. Honest charge spans the whole
    market campaign (external_search = 2 x market registry size), grouped by gate horizon."""
    panels = load_panels(market, start, cn_universe)
    close = panels["close"]
    campaign = 2 * len(defs)  # whole-market honest DSR floor (x2 = direction searched)
    long_short = market != "cn.stock"  # A股无个股做空
    extra: dict[str, Any] = {}
    if market == "cn.stock":
        from quant.core.market_structure import MarketStructure

        extra["construct"] = MarketStructure.from_market("cn.stock").as_construct()

    print(
        f"manifest[{market}]: {len(defs)} 策略,campaign n_trials={campaign},"
        f"面板 {close.shape[1]} 名 {close.index[0]:%Y-%m-%d}→{close.index[-1]:%Y-%m-%d}",
        flush=True,
    )

    # screen_pool 每次调用套一份闸配置 → 按 (fwd, holding) 分组
    groups: dict[tuple[int, int], list[FactorDef]] = defaultdict(list)
    for d in defs:
        groups[(d.fwd, d.holding)].append(d)

    scored: list[ScreenResult] = []
    for (fwd, holding), group_defs in sorted(groups.items()):
        report = screen_pool(
            [_recipe(d) for d in group_defs],
            panels,
            market=market,
            ledger_root=ledger_root,
            exp_id_prefix="mf",
            ic_threshold=ic_threshold if ic_threshold > 0 else None,
            fwd=fwd,
            holding=holding,
            long_short=long_short,
            ascending=False,
            search_direction=True,
            external_search=campaign,  # 全 market campaign 计费,不因分组减免
            vault_root=vault_root,
            progress=lambda line: print(line, flush=True),
            **extra,
        )
        scored.extend(report.scored)
    return scored


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--market", default=None, help="只跑此 market(缺省 = REGISTRY 全部 market)")
    ap.add_argument("--start", default="2010-01-01", help="cn.stock 面板起点")
    ap.add_argument("--cn-universe", default="hs300+zz500")
    ap.add_argument("--ledger-root", type=Path, default=ROOT / "research" / "ledger")
    ap.add_argument("--vault-root", type=Path, default=None)
    ap.add_argument("--ic-threshold", type=float, default=0.0, help=">0 开 IC 预筛;0 = 全过闸")
    ap.add_argument("--limit", type=int, default=None, help="每 market 只跑前 N 条(smoke)")
    args = ap.parse_args()

    by_market: dict[str, list[FactorDef]] = defaultdict(list)
    for d in REGISTRY:
        if args.market and d.market != args.market:
            continue
        by_market[d.market].append(d)

    if not by_market:
        print(f"没有匹配 --market={args.market} 的策略;REGISTRY 共 {len(REGISTRY)} 条", flush=True)
        return

    all_scored: list[ScreenResult] = []
    for market, defs in by_market.items():
        run_defs = defs[: args.limit] if args.limit else defs
        scored = run_market(
            market,
            run_defs,
            ledger_root=args.ledger_root,
            vault_root=args.vault_root,
            start=args.start,
            cn_universe=args.cn_universe,
            ic_threshold=args.ic_threshold,
        )
        all_scored.extend(scored)

    passed = [r for r in all_scored if r.verdict == "PASS"]
    print(
        f"\nmanifest 完成:过闸 {len(all_scored)} 条,PASS {len(passed)};"
        f"重跑幂等(ledger 跳过已跑)。PASS: {[r.exp_id for r in passed]}",
        flush=True,
    )


if __name__ == "__main__":
    main()
