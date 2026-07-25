"""Run the DECOUPLED alpha queue: assemble sources -> run_queue -> ledger.

The thin driver over the decoupled architecture (quant.alpha.sources + providers +
alpha_queue) — the counterpart to the coupled research/alpha_factory.py. Assembles the
requested authoring sources (generator / scouted / fundamental) into one AlphaDef batch,
wires the market's data providers, and runs the whole batch through the data-agnostic
runner (honest batch-size n_trials, idempotent). Adding a source or data axis is a flag
here, never a change to the queue.

    # fornax (fundamental needs cn_ashare; ohlcv needs the raw / jqdata):
    python research/alpha_queue_run.py --market cn.stock \
        --sources generator,scouted,fundamental --ledger-root ~/workspace/zc/aq_ledger
"""

from __future__ import annotations

import argparse
from pathlib import Path

from quant.alpha.providers import (
    BillboardProvider,
    FundamentalProvider,
    GuidanceProvider,
    MarginProvider,
    OHLCVProvider,
)
from quant.alpha.sources import (
    billboard_alphas,
    fundamental_alphas,
    generated_alphas,
    guidance_alphas,
    margin_alphas,
    scouted_alphas,
    zoo_alphas,
)
from quant.experiment.alpha_queue import run_queue

ROOT = Path(__file__).resolve().parent.parent
_SOURCES = {
    "generator": generated_alphas,
    "scouted": scouted_alphas,
    "fundamental": fundamental_alphas,
    "guidance": guidance_alphas,
    "margin": margin_alphas,
    "billboard": billboard_alphas,
    "zoo": zoo_alphas,
}
# a requested source that needs its own (non-ohlcv) provider -> the provider factory.
_EXTRA_PROVIDERS = {
    "fundamental": FundamentalProvider,
    "guidance": GuidanceProvider,
    "margin": MarginProvider,
    "billboard": BillboardProvider,
}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--market", default="cn.stock")
    ap.add_argument(
        "--sources",
        default="generator,scouted",
        help="comma: generator/scouted/fundamental/guidance/margin/billboard/zoo",
    )
    ap.add_argument("--ledger-root", type=Path, default=ROOT / "research" / "aq_ledger")
    ap.add_argument(
        "--cn-universe",
        default="hs300+zz500",
        help="cn.stock OHLCV universe (e.g. zz1000 for micro-cap where 龙虎榜 hot money lives)",
    )
    ap.add_argument("--start", default="2010-01-01")
    ap.add_argument("--limit", type=int, default=None, help="cap batch (smoke)")
    ap.add_argument("--n-jobs", type=int, default=1, help="parallel gate processes (CPU-bound)")
    ap.add_argument(
        "--prefect",
        action="store_true",
        help="run via Prefect alpha-queue flow (retries / observability)",
    )
    args = ap.parse_args()

    wanted = [s.strip() for s in args.sources.split(",") if s.strip()]
    alphas = []
    for s in wanted:
        fn = _SOURCES[s]
        # zoo supports --limit at the source (FactorSpec load is expensive)
        if s == "zoo":
            alphas.extend(fn(args.market, limit=args.limit))
        else:
            alphas.extend(fn(args.market))
    if args.limit and "zoo" not in wanted:
        alphas = alphas[: args.limit]

    providers: list[object] = [OHLCVProvider(start=args.start, cn_universe=args.cn_universe)]
    for s in wanted:
        if s == "fundamental":  # fundamental panels are universe-scoped, others cover full market
            providers.append(FundamentalProvider(args.market, universe=args.cn_universe))
        elif (factory := _EXTRA_PROVIDERS.get(s)) is not None:
            providers.append(factory(args.market))

    print(f"queue[{args.market}]: {len(alphas)} alphas from {wanted}", flush=True)
    run_kw = dict(
        alphas=alphas,
        providers=providers,
        ledger_root=args.ledger_root,
        n_jobs=args.n_jobs,
    )
    if args.prefect:
        from quant.scheduler.flows.alpha_queue import alpha_queue_flow

        results = alpha_queue_flow(**run_kw)  # type: ignore[arg-type]
    else:
        results = run_queue(**run_kw)  # type: ignore[arg-type]
    passed = sum(r.verdict == "PASS" for r in results)
    print(f"ran {len(results)} (rest idempotent-skipped); {passed} PASS -> {args.ledger_root}")


if __name__ == "__main__":
    main()
