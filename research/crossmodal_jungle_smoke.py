"""Cross-modal jungle smoke — the qs-srx epic DoD.

Runs the cross-modal miner on a REAL panel (CN ohlcv + fundamental, via the provider seam)
and charges the search for its own multiple testing, exactly as the price-only
``alpha_jungle_mine_e2e.py`` does — the difference is only *where the bundle comes from*:

    resolve_bundle(("ohlcv","fundamental"), "cn.stock", [OHLCVProvider, FundamentalProvider])

so a mined formula may combine price with pe/pb/roe/... (the thing Alpha101/GTJA191 — pure
price-volume, already REJECTed on liquid names — could never express). The point is NOT a PASS:
it is that the miner now searches the space the alpha-zoo REJECT told us to search (non-price
axes), and pays honestly for it (n_trials = the whole search count, read from the vault).

    scripts/fornax 'python research/crossmodal_jungle_smoke.py --universe hs300+zz500 --iterations 200'

Jungle proposes; the gates dispose.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from quant.alpha.jungle import mine_from_requirements
from quant.alpha.jungle.persist import save_zoo
from quant.alpha.providers import (
    FundamentalProvider,
    OHLCVProvider,
    resolve_bundle,
)
from quant.core.market_structure import MarketStructure
from quant.experiment.vault_gate import gate_vault_factor

LEDGER = Path(__file__).resolve().parent / "ledger"
HOLDING = 21
FAMILY = "crossmodal_jungle"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--universe", default="hs300+zz500", help="CN index basket")
    ap.add_argument("--start", default="2015-01-01")
    ap.add_argument("--iterations", type=int, default=200, help="search count (paid as n_trials)")
    ap.add_argument("--gate-top", type=int, default=5)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--json-out", type=Path, default=None)
    args = ap.parse_args()

    # The seam: providers self-load on fornax (jqdata). resolve_bundle merges ohlcv+fundamental
    # into one cross-modal bundle keyed by field name; the miner's allowlist follows those keys.
    providers = [
        OHLCVProvider(start=args.start, cn_universe=args.universe),
        FundamentalProvider("cn.stock", universe=args.universe),
    ]
    bundle = resolve_bundle(("ohlcv", "fundamental"), "cn.stock", providers)
    close = bundle["close"]
    fwd = close.pct_change(HOLDING, fill_method=None).shift(-HOLDING)
    xfields = sorted(
        k
        for k in bundle
        if k not in ("open", "open_", "high", "low", "close", "volume", "vwap", "amount")
    )
    print(
        f"[data] CN {args.universe}: {close.shape[1]} names x {close.shape[0]} sessions; "
        f"cross-modal fields = {xfields}"
    )

    # mine_from_requirements auto-widens the proposer vocabulary to the bundle's cross-modal
    # fields, so the search actually PROPOSES price x fundamental formulas (not just price).
    result = mine_from_requirements(
        ("ohlcv", "fundamental"),
        "cn.stock",
        providers,
        fwd,
        iterations=args.iterations,
        seed=args.seed,
    )
    zoo = result.zoo
    admitted = result.admission_curve[-1] if result.admission_curve else 0
    print(
        f"[zoo] {len(zoo)} held / {admitted} admitted / {result.evaluated} evaluated / "
        f"{result.failed_proposals} failed"
    )
    xm = [f for f in zoo.formulas() if any(x in f for x in xfields)]
    print(f"[cross-modal] {len(xm)} of {len(zoo)} survivors reference a non-price field")
    for f in xm[:10]:
        print(f"    {f}")
    if not len(zoo):
        print("nothing cleared the floor — an honest empty result.")
        return

    # THE SEAM: persist with n_candidates = the whole search count, then gate — the DSR pays for
    # every formula the search looked at, read back FROM the vault (nobody re-types the count).
    construct = MarketStructure.from_market("cn.stock").as_construct()
    factor_ids = save_zoo(
        zoo,
        bundle,
        fwd,
        n_candidates=args.iterations,
        universe=args.universe,
        prefix="xmjungle",
    )
    print(f"\n[vault] {len(factor_ids)} factors persisted; gating top {args.gate_top}:")
    print(f"{'verdict':8s} {'sharpe':>7s} {'rankIC':>8s}  formula")
    print("-" * 90)

    from quant import vault

    results = []
    for i, fid in enumerate(factor_ids[: args.gate_top]):
        _, meta = vault.load_factor(fid)
        ic = float(meta.metrics["rank_ic"])
        res = gate_vault_factor(
            fid,
            {"close": close},
            ledger_root=LEDGER,
            lookback=HOLDING,
            holding=HOLDING,
            long_short=False,  # A-shares: no single-stock short
            ascending=ic < 0,
            market="cn.stock",
            construct=construct,
            exp_id=f"xmjungle_{i}",
            use_ledger_trials=False,
            stack="alpha",
            # Canonical research family (CONTEXT.md) — not vault_xmjungle.
            family=FAMILY,
        )
        print(f"{res.verdict:8s} {float(res.sharpe):>+7.2f} {ic:>+8.4f}  {meta.recipe}")
        results.append(
            {
                "factor_id": fid,
                "verdict": res.verdict,
                "sharpe": float(res.sharpe),
                "rank_ic": ic,
                "formula": meta.recipe,
            }
        )

    print(
        f"\nfamily={FAMILY}: verdicts deflated for all {args.iterations} formulas the search "
        f"evaluated — a REJECT means the cross-modal edge did not survive paying for its own search."
    )
    if args.json_out:
        args.json_out.write_text(
            json.dumps(
                {
                    "universe": args.universe,
                    "iterations": args.iterations,
                    "zoo": len(zoo),
                    "cross_modal_survivors": len(xm),
                    "fields": xfields,
                    "gated": results,
                },
                indent=2,
                default=str,
            )
        )
        print(f"[json] {args.json_out}")


if __name__ == "__main__":
    main()
