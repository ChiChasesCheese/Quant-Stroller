"""ta 指标池过闸 battery:committed US 基线 → IC 预筛 → vault → 双闸 → ledger(幂等)。

镜像 research/alpha_factory.py 的诚实漏斗,池子换成 quant.alpha.library.load_ta()
(bukosabino ta,MIT,~77 个经典技术指标),计算走 compute_ta 宽面板逐列。

方向处理:指标无先验符号,按样本内 rank-IC 的符号选 higher=long 或翻转 —— 方向
是搜索的一部分,所以 **n_trials = 2 x 池大小**,DSR 为整个(指标 x 方向)搜索付费。
因子入 vault 前做 rank(axis=1, pct=True) 归一(ATR 类量纲指标跨票可比)。

数据:committed ~90 名美股基线(固定流动篮子,无 PIT 掩码)——结论只作
流动大盘上界读;PIT 宽截面(lake+SP500 掩码)重跑属 fornax 后续轮。

幂等:exp_id = tabat_us_<indicator>,已入账即跳过;重跑只补漏。

用法:uv run python research/library_battery.py [--limit 5] [--ic-threshold 0.015]
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from quant import vault
from quant.alpha.library import compute_ta, load_ta
from quant.data.baseline import load_us_stock_panels
from quant.experiment.ledger import load_ledger
from quant.experiment.vault_gate import gate_vault_factor

ROOT = Path(__file__).resolve().parents[1]


def rank_ic(factor: pd.DataFrame, close: pd.DataFrame, fwd: int) -> float:
    """Mean daily cross-sectional Spearman IC vs the fwd-day forward return."""
    fwd_ret = close.shift(-fwd).div(close).sub(1)
    daily = factor.rank(axis=1).corrwith(fwd_ret.rank(axis=1), axis=1)
    return float(daily.mean())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ledger-root", type=Path, default=ROOT / "research" / "ledger")
    ap.add_argument("--vault-root", type=Path, default=None)
    ap.add_argument("--ic-threshold", type=float, default=0.015)
    ap.add_argument("--fwd", type=int, default=5, help="IC 预筛的前向收益 horizon")
    ap.add_argument("--limit", type=int, default=None, help="cap pool (smoke)")
    args = ap.parse_args()

    specs = load_ta()
    names = sorted(specs)[: args.limit]
    pool = {n: specs[n] for n in names}
    n_trials = 2 * len(specs)  # 方向也是搜索:整池 x 2,与 --limit 无关(smoke 不减免)

    panels = load_us_stock_panels()  # committed baseline, L2 clean, full OHLCV
    close = panels["close"]
    print(
        f"battery[us.stock]: 池 {len(pool)}/{len(specs)},n_trials={n_trials},"
        f"基线 {close.shape[1]} 名 {close.index[0]:%Y-%m-%d}→{close.index[-1]:%Y-%m-%d}",
        flush=True,
    )

    feats, skipped = compute_ta(pool, panels)
    for n, why in skipped.items():
        print(f"SKIP  {n}: {why}", flush=True)

    try:
        done = set(load_ledger(args.ledger_root).get("exp_id", []))
    except Exception:
        done = set()

    screened = 0
    for name, raw in feats.items():
        exp_id = f"tabat_us_{name}"
        if exp_id in done:
            continue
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
                long_short=True,
                ascending=False,
                n_trials=n_trials,
                market="us.stock",
                exp_id=exp_id,
            )
            print(
                f"{res.verdict:6s} {exp_id:44s} ic={ic:+.4f} sharpe={res.sharpe:+.2f}",
                flush=True,
            )
            done.add(exp_id)
        except Exception as exc:
            print(f"FAIL  {exp_id}: {type(exc).__name__}: {exc}", flush=True)

    print(
        f"battery 完成:{screened} 过 IC 预筛并过闸(池 {len(pool)},计算失败 {len(skipped)});"
        f"重跑幂等补漏",
        flush=True,
    )


if __name__ == "__main__":
    main()
