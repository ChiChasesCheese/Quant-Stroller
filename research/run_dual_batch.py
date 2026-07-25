"""run_dual_batch — REGISTRY → dual-gate run_batch (qs-pdt5 consumer).

Mirror of ``run_manifest.py`` but the dual-gate leg: FactorDef → FactorRecipe →
``run_manifest_batch`` → ledger. Research-only ``screen_pool`` stays on run_manifest.

Honest DSR: ``direction_search=True`` → n_trials = 2 x campaign size (IC sign search).

用法(本地 US):
  QUANT_DATA_CACHE=/path/.baseline_cache uv run python research/run_dual_batch.py \\
    --market us.stock --limit 5 --ledger-root research/logs/dual_us
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from quant.experiment.manifest_batch import run_manifest_batch  # noqa: E402
from quant.experiment.screen import FactorRecipe  # noqa: E402
from research.run_manifest import load_panels  # noqa: E402
from research.strategies import REGISTRY, FactorDef  # noqa: E402


def _recipe(d: FactorDef) -> FactorRecipe:
    return FactorRecipe(
        id=d.id, name=d.id, family=d.family, compute=d.compute, source="run_dual_batch"
    )


def _pick(market: str, limit: int | None) -> list[FactorDef]:
    defs = [d for d in REGISTRY if d.market == market]
    if limit is None:
        return defs
    # diversify families first
    seen: set[str] = set()
    ordered: list[FactorDef] = []
    for d in defs:
        if d.family in seen:
            continue
        seen.add(d.family)
        ordered.append(d)
    for d in defs:
        if d not in ordered:
            ordered.append(d)
    return ordered[:limit]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--market", default="us.stock", choices=["us.stock", "cn.stock"])
    p.add_argument("--limit", type=int, default=None, help="cap defs (smoke); DSR still 2xN")
    p.add_argument("--ledger-root", type=Path, default=Path("research/logs/dual_batch"))
    p.add_argument("--start", default="2015-01-01")
    p.add_argument("--cn-universe", default="hs300")
    p.add_argument("--us-universe", default="baseline", choices=["baseline", "broad"])
    p.add_argument("--broad-universe-path", default=None)
    p.add_argument("--frac", type=float, default=0.2)
    p.add_argument("--max-names", type=int, default=40)
    p.add_argument("--family", default=None, help="ledger family (default dual_<market>)")
    args = p.parse_args()

    defs = _pick(args.market, args.limit)
    if not defs:
        print(f"no FactorDef for {args.market}", file=sys.stderr)
        return 2

    panels = load_panels(
        args.market,
        args.start,
        args.cn_universe,
        us_universe=args.us_universe,
        broad_path=args.broad_universe_path,
    )
    long_short = args.market != "cn.stock"
    family = args.family or f"dual_{args.market.split('.')[0]}"
    args.ledger_root.mkdir(parents=True, exist_ok=True)

    fwd = defs[0].fwd
    holding = defs[0].holding
    print(
        f"dual[{args.market}]: {len(defs)} recipes, direction_search=True → "
        f"n_trials={2 * len(defs)}, panel {panels['close'].shape}, "
        f"fwd={fwd} holding={holding}",
        flush=True,
    )
    t0 = time.time()
    report = run_manifest_batch(
        [_recipe(d) for d in defs],
        panels,
        family=family,
        ledger_root=args.ledger_root,
        market=args.market,
        direction_search=True,
        frac=args.frac,
        long_short=long_short,
        fwd=fwd,
        max_names=args.max_names,
        lookback=fwd,
        holding=holding,
    )
    elapsed = time.time() - t0
    print(
        f"done {datetime.now(tz=UTC):%H:%M:%S} wall={elapsed:.1f}s "
        f"honest_trials={int(report.honest_trials)} confirmed={len(report.confirmed)}",
        flush=True,
    )
    for s in report.scoreboard:
        sh = s.promotion.research.sharpe if s.promotion else float("nan")
        print(f"  {s.verdict:6s} {s.name:32s} sharpe={sh:+.3f}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
