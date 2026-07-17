"""The apples-to-apples test: gate the mined zoo as an ENSEMBLE, the way the paper uses it.

Single mined formulas all REJECT — correctly: each is one bet (size/liquidity/reversal),
breadth ~ 1, so IC ~ 0.045 buys Sharpe ~ 0.1-0.3, and DSR at n_trials=150 buries that. But
the paper never trades single formulas either: it feeds the whole repository into
LightGBM/MLP and reports the COMBINED signal's IC/IR. The fair test of that claim is to
combine our zoo with the repo's causal walk-forward ridge (the alpha_zoo_e2e pipeline) and
gate the ensemble.

Honesty notes, in order of importance:

* **Zoo-selection leak, and why REJECT is still safe.** Zoo membership was selected on
  FULL-SAMPLE IC (mine() scores against the whole history), which overlaps the gate's OOS
  folds — an UPWARD bias on the ensemble. Therefore: a REJECT here is conservative-safe
  (the edge failed even with the leak in its favour); only a PASS would require the
  no-selection control (--features all) before being believed.
* **The combiner itself is causal**: rolling_ridge fits betas walk-forward on past data
  only, embargo = holding-1 for the overlapping-target leak; combiner hyperparameters are
  copied verbatim from research/alpha_zoo_e2e.py (train=756, refit=21, alpha=10) — not
  tuned on this data.
* **n_trials = the search count (150)**, same bill as the single-formula gates: the
  ensemble aggregates rather than cherry-picks, but its feature set exists because a
  150-candidate search ran. The combiner's own design choices are not charged because
  nothing was tuned here.

    scripts/fornax 'python research/alpha_jungle_ensemble_e2e.py cn --iterations 150'
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from quant.alpha.jungle import MutationProposer, evaluate, mine, with_vwap
from quant.alpha.jungle.persist import save_zoo
from quant.core.market_structure import MarketStructure
from quant.experiment.harness import run_experiment
from quant.experiment.vault_gate import panel_signal
from quant.model.combine import rank_ic, rolling_ridge

LEDGER = Path(__file__).resolve().parent / "ledger"
HOLDING = 21
TRAIN, REFIT, RIDGE_ALPHA = 756, 21, 10.0  # verbatim from alpha_zoo_e2e — not tuned here


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("market", nargs="?", default="cn", choices=["cn", "us"])
    ap.add_argument("--universe", default="hs300+zz1000")
    ap.add_argument("--iterations", type=int, default=150)
    ap.add_argument(
        "--features",
        default="zoo",
        choices=["zoo", "all"],
        help="zoo = the selected repository (leak biases UP -> REJECT is safe); "
        "all = every evaluated candidate, no selection (the control a PASS would need)",
    )
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--json-out", type=Path, default=None)
    args = ap.parse_args()

    from research.alpha_jungle_mine_e2e import load_panels

    panels = with_vwap(load_panels(args.market, args.universe))
    close = panels["close"]
    fwd = close.pct_change(HOLDING, fill_method=None).shift(-HOLDING)
    print(
        f"[data] {args.market} {args.universe}: {close.shape[1]} names x {close.shape[0]} sessions"
    )

    # ---- reproduce the v2 mine exactly (deterministic proposer + seed) ----
    floors = {} if args.features == "zoo" else {"min_ic_tstat": 0.0, "min_effectiveness": 0.0}
    result = mine(
        panels,
        fwd,
        proposer=MutationProposer(seed=args.seed),
        iterations=args.iterations,
        seed=args.seed,
        capacity=None if args.features == "all" else 100,
        **floors,
    )
    zoo = result.zoo
    print(f"[zoo] {len(zoo)} formulas as features ({args.features}); evaluated {result.evaluated}")
    if len(zoo) < 3:
        print("too few features to combine — honest stop.")
        return

    # persist the feature set through the vault seam (provenance: the whole search)
    ids = save_zoo(
        zoo,
        panels,
        fwd,
        n_candidates=args.iterations,
        universe=args.universe,
        prefix=f"ajens_{args.features}",
    )
    print(f"[vault] {len(ids)} feature factors persisted")

    # ---- causal walk-forward combination (the paper's LightGBM step, our ridge) ----
    feats = {e.formula: evaluate(e.formula, panels).astype("float32") for e in zoo.entries()}
    score = rolling_ridge(
        feats, fwd, train=TRAIN, refit=REFIT, alpha=RIDGE_ALPHA, embargo=HOLDING - 1
    )
    ic = rank_ic(score, fwd)
    print(
        f"[ensemble] rank-IC mean {ic.mean():+.4f} (std {ic.std():.4f}, "
        f"IR {ic.mean() / (ic.std() + 1e-12):+.2f}) — compare the paper's ~0.05"
    )

    long_short = args.market != "cn"
    construct = (
        MarketStructure.from_market("cn.stock").as_construct() if args.market == "cn" else None
    )
    res = run_experiment(
        panel_signal(score, frac=0.2, long_short=long_short),
        {"close": close},
        family=f"ajens_{args.features}",
        lookback=HOLDING,
        holding=HOLDING,
        n_trials=args.iterations,  # the ensemble exists because a 150-candidate search ran
        ledger_root=LEDGER,
        market=f"{args.market}.stock",
        construct=construct,
        exp_id=f"ajens_{args.features}_{args.market}",
        use_ledger_trials=False,
        stack="alpha",
    )
    print(
        f"\n[gate] {res.verdict}  sharpe={res.sharpe:+.2f}  "
        f"(n_trials={args.iterations}; dsr_prob 见 ledger 行 — 判决数字的 SoT)"
    )
    if args.features == "zoo":
        print(
            "NOTE zoo selection used full-sample IC (upward leak): a REJECT above is "
            "conservative-safe; a PASS would need --features all before being believed."
        )

    if args.json_out:
        args.json_out.write_text(
            json.dumps(
                {
                    "market": args.market,
                    "features": args.features,
                    "n_features": len(feats),
                    "iterations": args.iterations,
                    "ensemble_rank_ic": round(float(ic.mean()), 5),
                    "ensemble_ic_ir": round(float(ic.mean() / (ic.std() + 1e-12)), 3),
                    "verdict": res.verdict,
                    "sharpe": round(float(res.sharpe), 3),
                },
                indent=2,
            )
        )
        print(f"wrote {args.json_out}")


if __name__ == "__main__":
    main()
