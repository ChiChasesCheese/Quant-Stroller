"""scout 种子过闸 battery:alpha_seeds_*.json → committed US 基线 → research 闸 → ledger(幂等)。

qs-hq6c:漏斗收敛进 ``quant.experiment.screen.screen_pool``(与 library_battery /
alpha_factory 等共享)。本脚本只剩:读种子 JSON → ``FactorRecipe``(公式自带方向
``fixed_direction``)→ 按 ``horizon_days`` 分组调用 ``screen_pool``。

诚实计费:``external_search`` / ``n_trials`` = 本轮扫描的论文数(``--n-trials`` 显式给)。
蒸馏本身是选择(扫 30 篇挑 3 条),DSR 为整个扫描-蒸馏过程付费,不只为幸存公式;分组
不减免该地板。无方向搜索(公式已带符号)。

双闸(``survivors_to_candidates`` → ``run_batch``)是 qs-7mm6 之后的 follow-up,本票只迁
research-gate 腿。

exp_id = sdbat_us_<seed_id> —— 与 fornax alpha2026 sweep 的 aq_* id 空间隔离,
不抢占 PIT 宽截面重跑(那边数据更好,这里只是流动大盘上界先读)。

用法:uv run python research/seeds_battery.py research/alpha_seeds_r2.json --n-trials 30
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd

from quant.alpha.formulaic import compile_formula
from quant.data.baseline import load_us_stock_panels
from quant.experiment.screen import FactorRecipe, ScreenReport, screen_pool

ROOT = Path(__file__).resolve().parents[1]


def seed_recipe(seed: dict[str, Any]) -> FactorRecipe:
    """One scout seed → FactorRecipe. Formula carries its own sign (no direction search)."""
    formula = str(seed["formula_py"])
    seed_id = str(seed["id"])

    def compute(panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return compile_formula(formula)(panels)

    return FactorRecipe(
        id=seed_id,
        name=str(seed.get("name", seed_id)),
        family=seed_id[:32],
        compute=compute,
        source="seeds_battery(scout)",
        recipe=formula,
        fixed_direction=True,
    )


def prepare_seed_panels(panels: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Formulaic compiler expects ``open_``; baseline panels expose ``open``."""
    out = dict(panels)
    if "open_" not in out and "open" in out:
        out["open_"] = out["open"]
    return out


def run_seeds_battery(
    seeds: list[dict[str, Any]],
    panels: dict[str, pd.DataFrame],
    *,
    n_trials: int,
    ledger_root: Path,
    vault_root: Path | None = None,
    holding: int = 21,
    progress: Callable[[str], None] | None = None,
) -> list[ScreenReport]:
    """Drain scout seeds through ``screen_pool``.

    Groups by ``horizon_days`` so each seed keeps its lookback; ``external_search=n_trials``
    nails the scan-size DSR floor on every group (grouping never under-charges).
    """
    if n_trials < 1:
        raise ValueError("n_trials (scan size) must be >= 1")

    panels = prepare_seed_panels(panels)
    groups: dict[int, list[FactorRecipe]] = defaultdict(list)
    for seed in seeds:
        fwd = int(seed.get("horizon_days") or 21)
        groups[fwd].append(seed_recipe(seed))

    reports: list[ScreenReport] = []
    for fwd, recipes in sorted(groups.items()):
        report = screen_pool(
            recipes,
            panels,
            market="us.stock",
            ledger_root=ledger_root,
            exp_id_prefix="sdbat",
            ic_threshold=None,
            fwd=fwd,
            holding=holding,
            long_short=True,
            ascending=False,
            search_direction=False,
            external_search=n_trials,
            vault_root=vault_root,
            progress=progress,
        )
        reports.append(report)
    return reports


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
    close = panels["close"]
    print(
        f"seeds_battery[us.stock]: 池 {len(seeds)},n_trials={args.n_trials},"
        f"基线 {close.shape[1]} 名",
        flush=True,
    )

    reports = run_seeds_battery(
        seeds,
        panels,
        n_trials=args.n_trials,
        ledger_root=args.ledger_root,
        vault_root=args.vault_root,
        progress=lambda line: print(line, flush=True),
    )
    n_scored = sum(len(r.scored) for r in reports)
    n_skipped = sum(len(r.skipped) for r in reports)
    print(
        f"seeds_battery 完成:{n_scored} 过闸(跳过 {n_skipped});"
        f"honest_trials={args.n_trials}(幂等,重跑补漏)",
        flush=True,
    )


if __name__ == "__main__":
    main()
