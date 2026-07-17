"""Run the Alpha-Jungle miner, then make it face our gate.

The paper (arXiv:2505.11122) mines formulas with an LLM+MCTS loop and reports the best ones.
This script runs that framework (``quant.alpha.jungle.mine``) and then does the thing the
paper does not: **charges the search for its own multiple testing**.

That accounting is the whole point. If the miner evaluates 200 formulas and we gate the best
5, ``n_trials=200`` — the Deflated Sharpe pays for every formula the search looked at, not
just the survivors. A miner is a machine for generating multiple-testing bias; a search score
is not a verdict. Jungle proposes; the gates dispose.

Three arms, so the paper's claims are testable rather than taken on faith:

* ``--proposer mutation``  the non-LLM baseline (free, deterministic, offline)
* ``--proposer claude``    the paper's method (needs ANTHROPIC_API_KEY; ~cents per run
                           thanks to the cached system prefix)
* ``--no-fsa``             the paper's own ablation — does Frequent Subtree Avoidance
                           actually find more effective alphas per generation?

    # fornax (CN = the paper's own market):
    scripts/fornax 'python research/alpha_jungle_mine_e2e.py cn --iterations 200'
    scripts/fornax 'python research/alpha_jungle_mine_e2e.py cn --no-fsa --iterations 200'
    scripts/fornax 'python research/alpha_jungle_mine_e2e.py cn --proposer claude --iterations 60'
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from quant.alpha.jungle import (
    ClaudeProposer,
    MutationProposer,
    OpenAICompatProposer,
    evaluate,
    frequent_subtrees,
    mine,
)
from quant.alpha.jungle.persist import save_zoo
from quant.alpha.jungle.score import score_alpha
from quant.core.market_structure import MarketStructure
from quant.experiment.vault_gate import gate_vault_factor

LEDGER = Path(__file__).resolve().parent / "ledger"
HOLDING = 21


def load_panels(market: str, universe: str) -> dict[str, pd.DataFrame]:
    if market == "cn":
        from quant.data.cn_ashare import cn_ohlcv_panels

        return cn_ohlcv_panels(universe)
    from research.alpha_jungle_e2e import load_us_bundle  # reuse the offline US path

    return load_us_bundle()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("market", nargs="?", default="cn", choices=["cn", "us"])
    ap.add_argument("--universe", default="hs300+zz1000", help="CN index basket")
    ap.add_argument(
        "--proposer",
        default="mutation",
        choices=["mutation", "claude", "openrouter", "deepseek", "moonshot", "ollama"],
        help="mutation = free offline baseline; the rest are LLM proposers. The paper's own "
        "Figure 6 rates Gemini-2.0-flash-lite (openrouter, free) ABOVE GPT-4.1 at 1/10 the cost.",
    )
    ap.add_argument("--model", default=None, help="override the provider's suggested model")
    ap.add_argument("--iterations", type=int, default=200, help="search count (paper: 1000-3000)")
    ap.add_argument("--no-fsa", action="store_true", help="ablate Frequent Subtree Avoidance")
    ap.add_argument("--gate-top", type=int, default=5, help="how many survivors to gate")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--json-out", type=Path, default=None)
    args = ap.parse_args()

    panels = load_panels(args.market, args.universe)
    close = panels["close"]
    fwd = close.pct_change(HOLDING, fill_method=None).shift(-HOLDING)
    label = f"CN {args.universe}" if args.market == "cn" else "US large-cap (offline)"
    print(
        f"[data] {label}: {close.shape[1]} names x {close.shape[0]} sessions "
        f"({close.index.min().date()} -> {close.index.max().date()})"
    )

    if args.proposer == "mutation":
        proposer = MutationProposer(seed=args.seed)
    elif args.proposer == "claude":
        proposer = ClaudeProposer() if args.model is None else ClaudeProposer(model=args.model)
    else:
        proposer = OpenAICompatProposer(provider=args.proposer, model=args.model)
    fsa_top_k = 0 if args.no_fsa else 5
    print(
        f"[search] proposer={args.proposer} iterations={args.iterations} "
        f"FSA={'off' if args.no_fsa else 'on'} seed={args.seed}\n"
    )

    result = mine(
        panels,
        fwd,
        proposer=proposer,
        iterations=args.iterations,
        fsa_top_k=fsa_top_k,
        seed=args.seed,
    )
    zoo = result.zoo

    print(
        f"[zoo] {len(zoo)} held / {result.admission_curve[-1] if result.admission_curve else 0} "
        f"admitted / {result.evaluated} evaluated / {result.failed_proposals} failed proposals "
        f"(t-stat floor: admission now means 'distinguishable from noise')"
    )
    if not len(zoo):
        print("nothing cleared the effectiveness floor — an honest empty result.")
        return

    motifs = frequent_subtrees(zoo.formulas(), top_k=5)
    print(f"[fsa] most frequent motifs in the zoo: {motifs or '(none)'}\n")

    print("top mined alphas by search score:")
    for e in zoo.top(10):
        s = score_alpha(evaluate(e.formula, panels), fwd)
        print(
            f"  eff={e.effectiveness:.3f} turn={s.turnover:.2f} stab={s.stability:.2f}  {e.formula}"
        )

    # ------------------------------------------------------------------ the gate
    # THE SEAM: persist the zoo to the vault with n_candidates = the WHOLE search count,
    # then gate through gate_vault_factor, which reads that bill back as the DSR's n_trials.
    # The honesty is structural — nobody re-types --iterations into the gate. (Our first run
    # passed n_trials by hand; it was honest only because the hand typed correctly.)
    long_short = args.market != "cn"  # A-shares: no single-stock short
    construct = (
        MarketStructure.from_market("cn.stock").as_construct() if args.market == "cn" else None
    )
    tag = f"{args.proposer}{'_nofsa' if args.no_fsa else ''}"
    factor_ids = save_zoo(
        zoo,
        panels,
        fwd,
        n_candidates=args.iterations,
        universe=args.universe if args.market == "cn" else "us_largecap",
        prefix=f"ajmine_{tag}",
    )
    print(f"\n[vault] {len(factor_ids)} factors persisted (extra.n_candidates={args.iterations})")
    print(f"gating the top {args.gate_top} via gate_vault_factor (n_trials read FROM the vault):")
    print(f"{'alpha':>5} {'verdict':8s} {'sharpe':>7s} {'rankIC':>8s}  formula")
    print("-" * 100)

    results = []
    for i, fid in enumerate(factor_ids[: args.gate_top]):
        from quant import vault

        _, meta = vault.load_factor(fid)
        ic = float(meta.metrics["rank_ic"])
        res = gate_vault_factor(
            fid,
            {"close": close},
            ledger_root=LEDGER,
            lookback=HOLDING,
            holding=HOLDING,
            long_short=long_short,
            # signed rank-IC from the artifact picks the trade direction: negative IC means
            # long the LOW scores (gate_vault_factor's ascending=True).
            ascending=ic < 0,
            market=f"{args.market}.stock",
            construct=construct,
            exp_id=f"ajmine_{tag}_{args.market}_{i}",
            use_ledger_trials=False,
            stack="alpha",
        )
        results.append(
            {
                "formula": meta.recipe,
                "factor_id": fid,
                "verdict": res.verdict,
                "sharpe": float(res.sharpe),
                "rank_ic": ic,
                "effectiveness": float(meta.metrics["effectiveness"]),
                "n_trials": int(res.detail.get("n_trials", -1)),
            }
        )
        print(f"{i:>5} {res.verdict:8s} {res.sharpe:>+7.2f} {ic:>+8.4f}  {meta.recipe}")
    print("-" * 100)

    best = max(results, key=lambda r: r["sharpe"])
    print(
        f"\nbest: {best['verdict']} sharpe={best['sharpe']:+.2f} rankIC={best['rank_ic']:+.4f}\n"
        f"  {best['formula']}\n"
        f"Verdicts are deflated for all {args.iterations} formulas the search evaluated\n"
        "(n_trials read from FactorMeta.extra.n_candidates, not from a flag) — a REJECT\n"
        "here means the edge did not survive paying for its own search."
    )

    if args.json_out:
        args.json_out.write_text(
            json.dumps(
                {
                    "market": args.market,
                    "proposer": args.proposer,
                    "fsa": not args.no_fsa,
                    "iterations": args.iterations,
                    "zoo_size": len(zoo),
                    "admitted": result.admission_curve[-1] if result.admission_curve else 0,
                    "evaluated": result.evaluated,
                    "failed_proposals": result.failed_proposals,
                    "admission_curve": result.admission_curve,
                    "motifs": motifs,
                    "gated": results,
                },
                indent=2,
            )
        )
        print(f"\nwrote {args.json_out}")


if __name__ == "__main__":
    main()
