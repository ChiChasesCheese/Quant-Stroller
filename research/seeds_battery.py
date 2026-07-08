"""scout 种子过闸 battery:alpha_seeds_*.json → committed US 基线 → 双闸 → ledger(幂等)。

与 research/library_battery.py 同一漏斗,池子换成 scout 轮蒸馏的 formulaic 种子
(公式自带方向,无方向搜索)。n_trials 默认 = 本轮扫描的论文数(--n-trials 显式给):
蒸馏本身是选择(扫 30 篇挑 3 条),DSR 为整个扫描-蒸馏过程付费,不只为幸存公式。

exp_id = sdbat_us_<seed_id> —— 与 fornax alpha2026 sweep 的 aq_* id 空间隔离,
不抢占 PIT 宽截面重跑(那边数据更好,这里只是流动大盘上界先读)。

用法:uv run python research/seeds_battery.py research/alpha_seeds_r2.json --n-trials 30
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from quant import vault
from quant.alpha.formulaic import FormulaError, compile_formula
from quant.data.baseline import load_us_stock_panels
from quant.experiment.ledger import load_ledger
from quant.experiment.vault_gate import gate_vault_factor

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("seeds", type=Path, help="alpha_seeds_*.json(候选 schema)")
    ap.add_argument(
        "--n-trials", type=int, required=True, help="本轮扫描-蒸馏的诚实搜索规模(如扫描论文数)"
    )
    ap.add_argument("--ledger-root", type=Path, default=ROOT / "research" / "ledger")
    ap.add_argument("--vault-root", type=Path, default=None)
    args = ap.parse_args()

    seeds = json.loads(args.seeds.read_text())
    panels = load_us_stock_panels()
    panels["open_"] = panels["open"]
    close = panels["close"]
    print(
        f"seeds_battery[us.stock]: 池 {len(seeds)},n_trials={args.n_trials},"
        f"基线 {close.shape[1]} 名",
        flush=True,
    )

    try:
        done = set(load_ledger(args.ledger_root).get("exp_id", []))
    except Exception:
        done = set()

    for c in seeds:
        exp_id = f"sdbat_us_{c['id']}"
        if exp_id in done:
            continue
        try:
            factor = compile_formula(c["formula_py"])(panels)
        except (FormulaError, ValueError, KeyError, TypeError) as exc:
            print(f"SKIP  {exp_id}: {type(exc).__name__}: {exc}", flush=True)
            continue
        long_fmt = (
            factor.rename_axis(index="datetime", columns="instrument")
            .stack()
            .rename("value")
            .reset_index()
        )
        try:
            vault.save_factor(
                long_fmt,
                vault.FactorMeta(
                    factor_id=exp_id,
                    name=str(c.get("name", c["id"])),
                    family=str(c["id"])[:32],
                    source="seeds_battery(scout)",
                    recipe=c["formula_py"],
                    extra={
                        "n_candidates": args.n_trials,
                        "paper": str(c.get("source", "")),
                        "mechanism": str(c.get("mechanism", ""))[:200],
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
                lookback=int(c.get("horizon_days") or 21),
                holding=21,
                long_short=True,
                ascending=False,
                n_trials=args.n_trials,
                market="us.stock",
                exp_id=exp_id,
            )
            print(f"{res.verdict:6s} {exp_id:44s} sharpe={res.sharpe:+.2f}", flush=True)
            done.add(exp_id)
        except Exception as exc:
            print(f"FAIL  {exp_id}: {type(exc).__name__}: {exc}", flush=True)

    print("seeds_battery 完成(幂等,重跑补漏)", flush=True)


if __name__ == "__main__":
    main()
