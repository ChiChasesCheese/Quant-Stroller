"""Is 20% a year reachable? — answered against the only honest reference: levered buy-and-hold.

    uv run python research/target_20pct_feasibility.py

"Find a strategy that makes 20%, or prove it cannot be done" is not decidable as stated, because a
return target says nothing on its own: any positive edge reaches any return target at enough
leverage, and every edge reaches ruin at enough leverage. It becomes decidable in the two
coordinates the ledger measures — **Sharpe** and **drawdown**:

    to earn an excess return R at Sharpe S you must run vol = R / S,
    and a book run at vol sigma draws down in proportion to sigma.

Which immediately produces the reference this script is built around. Plain SPY buy-and-hold is in
the ledger as a **control arm** (``e2e_buy_hold``) and measured Sharpe **0.808** over 2015-2026.
Levering it about 1.5x reaches 20% a year. So 20% is not hard to *reach* — it is hard to reach
**better than that**, and any candidate that needs more leverage, or draws down deeper at the same
return, is worse than doing nothing clever at all.

Three corrections keep the comparison honest, each of which changed the answer when applied:

* **control arms are not candidates.** ``e2e_buy_hold`` is the thing being beaten, not a strategy;
* **overlay Sharpe is mostly beta.** The best-looking row, ``vrp_multihorizon_realvol`` at Sharpe
  0.987, carries beta 0.702 and correlation 0.838 to its benchmark. Its **information ratio is
  0.034** — the active return per unit of active risk is approximately nothing, and levering it is
  levering equity beta wearing a strategy's name. So candidates are ranked on IR against their
  control, not on raw Sharpe;
* **a Sharpe the sample cannot establish is not a Sharpe.** Each row is shown against
  ``breakeven_sharpe`` at its own length and its family's cumulative trial count. Buy-and-hold
  itself fails that bar over 11.3 years — which is worth stating plainly rather than hiding, because
  it means this window cannot even confirm that owning equities works.

Financing is charged on the borrowed portion at the same time-varying UST3M series the harness
charges experiments with, so the leverage arithmetic and the experiment arithmetic cannot drift.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.data.macro.rates import short_rate_series
from quant.experiment.ledger import ARMS, LedgerRoot, family_history, load_ledger
from quant.experiment.stats import breakeven_sharpe

OUT_JSON = Path("research/target_20pct_feasibility.json")
TARGET_TOTAL_RETURN = 0.20

#: A $0.5M propshop account does not survive every drawdown, and "steep" versus "over" is not a
#: matter of taste.
BANDS = ((0.25, "tolerable"), (0.40, "steep"), (0.60, "career-ending"))


def band(dd: float) -> str:
    for edge, name in BANDS:
        if dd <= edge:
            return name
    return "ruin"


def leverage_for(excess: float, rf: float) -> float | None:
    """k such that k*excess - (k-1)*rf = TARGET - rf. None if the edge never gets there."""
    denom = excess - rf
    if denom <= 0:
        return None
    return (TARGET_TOTAL_RETURN - rf) / denom


def main() -> None:
    led = load_ledger(LedgerRoot.canonical())
    idx = pd.date_range("2006-01-01", "2026-07-01", freq="B", tz="UTC")
    rate_series, rate_source = short_rate_series(idx)
    rf = float(pd.Series(rate_series).mean())
    print(
        f"financing: mean UST3M {rf:.3%}  [{rate_source}]   target {TARGET_TOTAL_RETURN:.0%} total\n"
    )

    measured = led[
        led[["ts_ann_vol", "ts_max_drawdown", "ts_sharpe", "ts_n_obs"]].notna().all(axis=1)
        & (led["ts_ann_vol"] > 0.005)
    ].copy()

    def describe(r: pd.Series) -> dict[str, object] | None:
        sharpe, vol = float(r["ts_sharpe"]), float(r["ts_ann_vol"])
        mdd = abs(float(r["ts_max_drawdown"]))
        ppy = 252 if pd.isna(r.get("periods_per_year")) else int(r["periods_per_year"])
        n_obs = int(r["ts_n_obs"])
        k = leverage_for(sharpe * vol, rf)
        if k is None:
            return None
        bar = breakeven_sharpe(
            n_obs=n_obs,
            n_trials=max(1, family_history(LedgerRoot.canonical(), str(r["family"]))[0]),
            periods_per_year=ppy,
        )
        return {
            "family": str(r["family"]),
            "exp_id": str(r["exp_id"]),
            "arm": str(r.get("arm") or ""),
            "verdict": str(r.get("verdict") or ""),
            "sharpe": round(sharpe, 3),
            "ir": None
            if pd.isna(r.get("ts_information_ratio"))
            else round(float(r["ts_information_ratio"]), 3),
            "beta": None if pd.isna(r.get("ts_beta")) else round(float(r["ts_beta"]), 3),
            "vol": round(vol, 4),
            "max_dd": round(mdd, 4),
            "years": round(n_obs / ppy, 1),
            "leverage": round(k, 2),
            "levered_vol": round(k * vol, 4),
            "levered_max_dd": round(k * mdd, 4),
            "band": band(k * mdd),
            "bar": round(bar, 3),
            "confirmable": bool(sharpe >= bar),
        }

    # --- the reference: what levering plain beta costs -------------------------------------
    controls = [
        d for d in (describe(r) for _, r in measured[measured["arm"] == "control"].iterrows()) if d
    ]
    controls.sort(key=lambda d: d["leverage"])  # type: ignore[index,return-value]
    print("REFERENCE — control arms (buy-and-hold and friends), levered to the target:")
    for c in controls:
        print(
            f"  {c['exp_id'][:28]:28} SR {c['sharpe']:5.3f}  {c['years']:4.1f}y  lever {c['leverage']:4.2f}"
            f"  -> vol {c['levered_vol']:5.1%}  dd {c['levered_max_dd']:5.1%} ({c['band']})"
            f"   bar {c['bar']:.3f} {'PASS' if c['confirmable'] else 'below bar'}"
        )
    # The reference has to be a control that pays real costs. Several control arms in this ledger
    # are deliberately cost-free idealisations (the ``_c0`` overnight arms exist to isolate what
    # the cost wall takes away), and the shallowest drawdown among *those* describes a world nobody
    # trades in. Buy-and-hold is the honest reference: it is the thing a client could do instead.
    ref = next((c for c in controls if c["exp_id"] == "e2e_buy_hold"), None)
    ref_dd = float(ref["levered_max_dd"]) if ref else None  # type: ignore[arg-type]
    if ref_dd is None:
        print("\n  (no plain buy-and-hold control in the ledger — no reference)\n")
    else:
        print(
            f"\n  => reference is plain buy-and-hold with real costs: {TARGET_TOTAL_RETURN:.0%} a year "
            f"costs a {ref_dd:.1%} drawdown. Cost-free control arms (_c0) are excluded — they "
            f"describe a world nobody trades in.\n"
        )

    # --- candidates: strategy arms only ------------------------------------------------------
    strat = measured[measured["arm"].fillna(ARMS[0]) != "control"]
    cands = [d for d in (describe(r) for _, r in strat.iterrows()) if d]
    best: dict[str, dict[str, object]] = {}
    for c in cands:
        fam = str(c["family"])
        if fam not in best or float(c["leverage"]) < float(best[fam]["leverage"]):  # type: ignore[arg-type]
            best[fam] = c
    ranked = sorted(best.values(), key=lambda d: float(d["leverage"]))  # type: ignore[arg-type]

    print(
        f"{'family':28} {'SR':>6} {'IR':>6} {'beta':>5} {'yrs':>5} {'lever':>6} {'->dd':>7} {'band':>14} {'conf':>5}"
    )
    for c in ranked:
        ir = "  n/a" if c["ir"] is None else f"{float(c['ir']):6.3f}"  # type: ignore[arg-type]
        bt = "  n/a" if c["beta"] is None else f"{float(c['beta']):5.2f}"  # type: ignore[arg-type]
        print(
            f"{str(c['family'])[:28]:28} {float(c['sharpe']):6.3f} {ir} {bt} {float(c['years']):5.1f} "  # type: ignore[arg-type]
            f"{float(c['leverage']):6.2f} {float(c['levered_max_dd']):7.1%} {c['band']!s:>14} "  # type: ignore[arg-type]
            f"{'yes' if c['confirmable'] else 'no':>5}"
        )

    # --- the verdict ------------------------------------------------------------------------
    print("\nverdict filters, applied in order:")
    step = [c for c in ranked if c["confirmable"]]
    print(f"  reach 20% at all                                  : {len(ranked)}")
    print(f"  ... at a Sharpe their own sample can establish     : {len(step)}")
    step2 = [c for c in step if float(c["levered_max_dd"]) <= 0.40]  # type: ignore[arg-type]
    print(f"  ... and a levered drawdown <= 40%                  : {len(step2)}")
    step3 = [c for c in step2 if c["ir"] is not None and float(c["ir"]) > 0.2]  # type: ignore[arg-type]
    print(f"  ... and an information ratio > 0.2 vs its control  : {len(step3)}")
    if ref_dd is not None:
        step4 = [c for c in step3 if float(c["levered_max_dd"]) < ref_dd]  # type: ignore[arg-type]
        print(f"  ... and a shallower drawdown than levered beta     : {len(step4)}")
    else:
        step4 = step3
    for c in step4:
        print(f"      SURVIVOR: {c['family']} / {c['exp_id']}")

    print("\nread the other way — what the target demands:")
    ratio = float((measured["ts_max_drawdown"].abs() / measured["ts_ann_vol"]).median())
    for dd_cap, label in ((0.25, "tolerable"), (0.40, "steep")):
        vol_cap = dd_cap / ratio
        print(
            f"  drawdown capped at {dd_cap:.0%} ({label}) -> vol <= {vol_cap:.1%} -> "
            f"Sharpe >= {(TARGET_TOTAL_RETURN - rf) / vol_cap:.2f}   (ledger median dd/vol = {ratio:.2f})"
        )

    OUT_JSON.write_text(
        json.dumps(
            {
                "generated": datetime.now(tz=UTC).isoformat(),
                "target_total_return": TARGET_TOTAL_RETURN,
                "financing_rate": rf,
                "financing_source": rate_source,
                "reference_controls": controls,
                "candidates": ranked,
                "survivors": step4,
            },
            indent=2,
            default=str,
        )
    )
    print(f"\nwrote {OUT_JSON}")


if __name__ == "__main__":
    main()
