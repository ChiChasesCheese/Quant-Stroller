"""ta 指标池过闸 battery:US/CN 面板 → IC 预筛 → vault → 双闸 → ledger(幂等)。

镜像 research/alpha_factory.py 的诚实漏斗,池子换成 quant.alpha.library.load_ta()
(bukosabino ta,MIT,~77 个经典技术指标),计算走 compute_ta 宽面板逐列。

方向处理:指标无先验符号,按样本内 rank-IC 的符号选 higher=long 或翻转 —— 方向
是搜索的一部分,所以 **n_trials = 2 x 池大小**,DSR 为整个(指标 x 方向)搜索付费。
因子入 vault 前做 rank(axis=1, pct=True) 归一(ATR 类量纲指标跨票可比)。

数据:--market us.stock(默认)= committed ~90 名美股基线(固定流动篮子,无 PIT
掩码,结论只作流动大盘上界读);--market cn.stock = jqdata PIT 面板(fornax 上跑,
散户驱动市场 = 这些价量指标的原生战场),long-only + MarketStructure(T+1/涨跌停/
无做空)+ A股日历年化。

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

import numpy as np
import pandas as pd

from quant import vault
from quant.alpha.library import compute_ta, load_ta
from quant.data.baseline import load_us_stock_panels
from quant.experiment.ledger import load_ledger
from quant.experiment.vault_gate import gate_vault_factor

ROOT = Path(__file__).resolve().parents[1]


def load_panels(market: str, start: str, cn_universe: str) -> dict[str, pd.DataFrame]:
    """us.stock -> committed 基线(本机离线);cn.stock -> jqdata PIT 面板(fornax)。"""
    if market == "cn.stock":
        from quant.data.panel import ohlcv_panels

        since = datetime.fromisoformat(start).replace(tzinfo=UTC)
        return ohlcv_panels("cn.stock", since, datetime.now(tz=UTC), cn_universe=cn_universe)
    return load_us_stock_panels()


def rank_ic(factor: pd.DataFrame, close: pd.DataFrame, fwd: int) -> float:
    """Mean daily cross-sectional Spearman IC vs the fwd-day forward return."""
    fwd_ret = close.shift(-fwd).div(close).sub(1)
    daily = factor.rank(axis=1).corrwith(fwd_ret.rank(axis=1), axis=1)
    return float(daily.mean())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--market", default="us.stock", choices=["us.stock", "cn.stock"])
    ap.add_argument(
        "--pool",
        default="ta",
        choices=["ta", "tsfresh"],
        help="指标池:ta(默认)或 tsfresh(rolling-apply 慢,建议 fornax tmux)",
    )
    ap.add_argument("--start", default="2010-01-01", help="cn.stock 面板起点")
    ap.add_argument("--cn-universe", default="hs300+zz500")
    ap.add_argument("--ledger-root", type=Path, default=ROOT / "research" / "ledger")
    ap.add_argument("--vault-root", type=Path, default=None)
    ap.add_argument("--ic-threshold", type=float, default=0.015)
    ap.add_argument("--fwd", type=int, default=5, help="IC 预筛的前向收益 horizon")
    ap.add_argument("--limit", type=int, default=None, help="cap pool (smoke)")
    ap.add_argument(
        "--spec-timeout",
        type=int,
        default=120,
        help="每 spec 计算墙钟上限秒(O(n^2) 病态计算器如 approximate_entropy 会超时 SKIP,如实报)",
    )
    args = ap.parse_args()

    if args.pool == "tsfresh":
        from quant.alpha.library import load_tsfresh

        specs = load_tsfresh()
    else:
        specs = load_ta()
    names = sorted(specs)[: args.limit]
    pool = {n: specs[n] for n in names}
    n_trials = 2 * len(specs)  # 方向也是搜索:整池 x 2,与 --limit 无关(smoke 不减免)
    mkt = args.market.split(".")[0]
    long_short = args.market != "cn.stock"  # A股无个股做空:long-only book
    extra_kwargs: dict[str, Any] = {}
    if args.market == "cn.stock":
        from quant.core.market_structure import MarketStructure

        extra_kwargs["construct"] = MarketStructure.from_market("cn.stock").as_construct()

    panels = load_panels(args.market, args.start, args.cn_universe)
    close = panels["close"]
    print(
        f"battery[{args.market}]: 池 {len(pool)}/{len(specs)},n_trials={n_trials},"
        f"基线 {close.shape[1]} 名 {close.index[0]:%Y-%m-%d}→{close.index[-1]:%Y-%m-%d}",
        flush=True,
    )

    # 每 spec 一个墙钟预算:SIGALRM 在 rolling.apply 的 python 回调间必然触发,
    # TimeoutError 被 compute_ta 的 per-spec try/except 接住 -> 如实 SKIP,不拖全场。
    def _alarm(_sig: int, _frm: object) -> None:
        raise TimeoutError(f"spec 超过 {args.spec_timeout}s 墙钟预算")

    signal.signal(signal.SIGALRM, _alarm)

    try:
        done = set(load_ledger(args.ledger_root).get("exp_id", []))
    except Exception:
        done = set()

    screened = 0
    n_skipped = 0
    # 流式:算一个 -> IC -> 过闸 -> 打印。中断最多损失一个 spec,进度实时可见。
    for name in names:
        exp_id = f"tabat_{mkt}_{name}"
        if exp_id in done:
            continue
        signal.alarm(args.spec_timeout)
        try:
            feats, skipped = compute_ta({name: pool[name]}, panels)
        finally:
            signal.alarm(0)
        if name in skipped:
            n_skipped += 1
            print(f"SKIP  {name}: {skipped[name]}", flush=True)
            continue
        raw = feats[name]
        ic = rank_ic(raw, close, args.fwd)
        if not np.isfinite(ic) or abs(ic) < args.ic_threshold:
            continue
        screened += 1
        direction = "flip" if ic < 0 else "long"
        directed = (-raw if ic < 0 else raw).rank(axis=1, pct=True)
        long_fmt = (
            directed.rename_axis(index="datetime", columns="instrument")
            .stack()
            .rename("value")
            .reset_index()
        )
        try:
            vault.save_factor(
                long_fmt,
                vault.FactorMeta(
                    factor_id=exp_id,
                    name=name,
                    family=pool[name].family,
                    source="library_battery(ta)",
                    recipe=f"{name} [{direction}] rank_pct",
                    metrics={"rank_ic": round(abs(ic), 5)},
                    extra={
                        "n_candidates": n_trials,
                        "direction": direction,
                        "library": pool[name].source,
                    },
                ),
                root=args.vault_root,
                overwrite=True,
            )
            res = gate_vault_factor(
                exp_id,
                {"close": close},
                ledger_root=args.ledger_root,
                vault_root=args.vault_root,
                lookback=args.fwd,
                holding=21,
                long_short=long_short,
                ascending=False,
                n_trials=n_trials,
                market=args.market,
                exp_id=exp_id,
                **extra_kwargs,
            )
            print(
                f"{res.verdict:6s} {exp_id:44s} ic={ic:+.4f} sharpe={res.sharpe:+.2f}",
                flush=True,
            )
            done.add(exp_id)
        except Exception as exc:
            print(f"FAIL  {exp_id}: {type(exc).__name__}: {exc}", flush=True)

    print(
        f"battery 完成:{screened} 过 IC 预筛并过闸(池 {len(pool)},计算失败/超时 {n_skipped});"
        f"重跑幂等补漏",
        flush=True,
    )


if __name__ == "__main__":
    main()
