"""ta 指标池过闸 battery:US/CN 面板 → IC 预筛 → vault → research 闸 → ledger(幂等)。

qs-kuuy.3:漏斗逻辑收敛进 quant.experiment.screen.screen_pool(与 alpha_factory / seeds_battery
等 7 个脚本共享的 research-gate 因子漏斗深模块)。本脚本只剩:池构建(load_ta → FactorRecipe)、
面板加载、每 spec 墙钟预算,其余(IC 预筛/方向搜索/vault/gate_vault_factor/ledger 幂等/诚实 DSR)
由 screen_pool 承担。

方向处理:指标无先验符号,按样本内 rank-IC 的符号选 higher=long 或翻转 —— 方向是搜索的一部分,
所以 **n_trials = 2 x 池大小**,DSR 为整个(指标 x 方向)搜索付费。--limit 只减 smoke 跑的数量,
不减免诚实计费(screen_pool 的 external_search 地板钉住全池 2x)。因子入 vault 前 rank(axis=1,
pct=True) 归一(ATR 类量纲指标跨票可比,由 screen_pool 做)。

数据:--market us.stock(默认)= committed ~90 名美股基线(固定流动篮子,无 PIT 掩码,结论只作
流动大盘上界读);--market cn.stock = jqdata PIT 面板(fornax 上跑)long-only + MarketStructure。

幂等:exp_id = tabat_<us|cn>_<indicator>,已入账即跳过;重跑只补漏。

用法:uv run python research/library_battery.py [--market cn.stock] [--limit 5]
fornax:scripts/fornax 'CN_DATASET=~/dataset/cn_stock PYTHONPATH=src \\
  ~/miniconda3/envs/zc/bin/python research/library_battery.py --market cn.stock'
"""

from __future__ import annotations

import argparse
import signal
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from quant.alpha.library import compute_ta, load_ta
from quant.data.baseline import load_us_stock_panels
from quant.experiment.screen import FactorRecipe, screen_pool

ROOT = Path(__file__).resolve().parents[1]


def load_panels(market: str, start: str, cn_universe: str) -> dict[str, pd.DataFrame]:
    """us.stock -> committed 基线(本机离线);cn.stock -> jqdata PIT 面板(fornax)。"""
    if market == "cn.stock":
        from quant.data.panel import ohlcv_panels

        since = datetime.fromisoformat(start).replace(tzinfo=UTC)
        return ohlcv_panels("cn.stock", since, datetime.now(tz=UTC), cn_universe=cn_universe)
    return load_us_stock_panels()


def _make_compute(name: str, spec: Any, spec_timeout: int):  # type: ignore[no-untyped-def]
    """A recipe's ``compute``: run one ta spec under a per-spec wall-clock budget. A
    SIGALRM in rolling.apply's python callback raises TimeoutError; a compute_ta per-spec
    failure surfaces as its ``skipped`` reason — both propagate as an exception that
    screen_pool records as a SKIP (never a silent drop)."""

    def compute(panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
        signal.alarm(spec_timeout)
        try:
            feats, skipped = compute_ta({name: spec}, panels)
        finally:
            signal.alarm(0)
        if name in skipped:
            raise RuntimeError(str(skipped[name]))
        return feats[name]

    return compute


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--market", default="us.stock", choices=["us.stock", "cn.stock"])
    ap.add_argument("--pool", default="ta", choices=["ta", "tsfresh"])
    ap.add_argument("--start", default="2010-01-01", help="cn.stock 面板起点")
    ap.add_argument("--cn-universe", default="hs300+zz500")
    ap.add_argument("--ledger-root", type=Path, default=ROOT / "research" / "ledger")
    ap.add_argument("--vault-root", type=Path, default=None)
    ap.add_argument("--ic-threshold", type=float, default=0.015)
    ap.add_argument("--fwd", type=int, default=5, help="IC 预筛的前向收益 horizon")
    ap.add_argument("--limit", type=int, default=None, help="cap pool (smoke)")
    ap.add_argument("--spec-timeout", type=int, default=120, help="每 spec 计算墙钟上限秒")
    args = ap.parse_args()

    if args.pool == "tsfresh":
        from quant.alpha.library import load_tsfresh

        specs = load_tsfresh()
    else:
        specs = load_ta()
    names = sorted(specs)[: args.limit]

    long_short = args.market != "cn.stock"  # A股无个股做空:long-only book
    extra_kwargs: dict[str, Any] = {}
    if args.market == "cn.stock":
        from quant.core.market_structure import MarketStructure

        extra_kwargs["construct"] = MarketStructure.from_market("cn.stock").as_construct()

    # 每 spec 一个墙钟预算:SIGALRM 在 rolling.apply 的 python 回调间必然触发。
    def _alarm(_sig: int, _frm: object) -> None:
        raise TimeoutError(f"spec 超过 {args.spec_timeout}s 墙钟预算")

    signal.signal(signal.SIGALRM, _alarm)

    recipes = [
        FactorRecipe(
            id=name,
            name=name,
            family=specs[name].family,
            compute=_make_compute(name, specs[name], args.spec_timeout),
            source="library_battery(ta)",
        )
        for name in names
    ]

    panels = load_panels(args.market, args.start, args.cn_universe)
    close = panels["close"]
    print(
        f"battery[{args.market}]: 池 {len(recipes)}/{len(specs)},n_trials={2 * len(specs)},"
        f"基线 {close.shape[1]} 名 {close.index[0]:%Y-%m-%d}→{close.index[-1]:%Y-%m-%d}",
        flush=True,
    )

    report = screen_pool(
        recipes,
        panels,
        market=args.market,
        ledger_root=args.ledger_root,
        exp_id_prefix="tabat",
        ic_threshold=args.ic_threshold,
        fwd=args.fwd,
        holding=21,
        long_short=long_short,
        ascending=False,
        search_direction=True,
        external_search=2 * len(specs),  # --limit smoke 不减免诚实全池 DSR
        vault_root=args.vault_root,
        progress=lambda line: print(line, flush=True),
        **extra_kwargs,
    )

    print(
        f"battery 完成:{len(report.scored)} 过 IC 预筛并过闸(池 {len(recipes)},"
        f"跳过 {len(report.skipped)});重跑幂等补漏",
        flush=True,
    )


if __name__ == "__main__":
    main()
