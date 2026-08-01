"""What would we have deployed without the gates, and what was actually wrong with each?

    uv run python research/counterfactual_no_gates.py

The gates have produced 422 REJECTs against 15 PASSes, and a fair question follows: is that a
research programme finding nothing, or a filter doing its job? The two look identical from the
outside. They are distinguishable from the inside, because the ledger records *why* each row
died — so the counterfactual "which of these would a shop without gates have put money on" is
answerable rather than rhetorical.

The naive rule modelled here is the one an undisciplined shop actually uses: **take the best
Sharpe in each research direction, and if it clears ~0.8, deploy it.** No multiple-testing charge,
no control arm, no cost sensitivity, no beta decomposition. That is not a strawman — every
ingredient it omits was omitted by this repo at some point, and each omission is a fixed defect
with a ticket.

Each naive pick is then classified by what the ledger says was really wrong with it. The classes
are ordered by how badly they mislead, not by how often they occur:

* **degenerate** — the number is not a measurement at all (a ruined book's Sharpe);
* **not a strategy** — the row is a control arm or a benchmark, i.e. the thing to beat;
* **cost fiction** — it only exists at a cost assumption nobody trades at;
* **levered beta** — high Sharpe, but the information ratio against its own benchmark is ~0;
* **multiple testing** — a real-looking number produced by enough searching;
* **survived** — nothing here says it is fake. These are the honest candidates.

The output is deliberately per-row, because the interesting content is the individual autopsies,
not the count.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.experiment.ledger import LedgerRoot, load_ledger

OUT_JSON = Path("research/counterfactual_no_gates.json")
#: What an undisciplined shop calls "good enough to trade".
NAIVE_SHARPE = 0.8
#: Above this, a Sharpe is not a measurement — it is a ruined equity path divided by a dead vol.
DEGENERATE_ABS_SHARPE = 10.0
#: An overlay/timing book whose active return per unit of active risk is below this is beta.
IR_FLOOR = 0.2


def classify(row: pd.Series, led: pd.DataFrame) -> tuple[str, str]:
    """Why this naive pick is not what it looks like. Returns (class, one-line evidence)."""
    sharpe = float(row["sharpe"])
    exp_id = str(row["exp_id"])

    if abs(sharpe) > DEGENERATE_ABS_SHARPE:
        return "degenerate", f"Sharpe {sharpe:+.1f} — a ruined book, not a measurement"

    if str(row.get("arm") or "") == "control":
        return "not a strategy", "arm=control — this row IS the benchmark, not a candidate"

    # a zero-cost arm is a diagnostic; the same family's real-cost row is the honest number
    if exp_id.endswith("_c0") or "_c0_" in exp_id:
        fam = led[(led["family"] == row["family"]) & (~led["exp_id"].str.contains("_c0"))]
        best_real = fam["sharpe"].max() if len(fam) else float("nan")
        return (
            "cost fiction",
            f"zero-cost arm; same family at real cost tops out at {best_real:+.3f}",
        )

    ir = row.get("ts_information_ratio")
    beta = row.get("ts_beta")
    if pd.notna(ir) and pd.notna(beta) and float(ir) < IR_FLOOR and abs(float(beta)) > 0.3:
        return "levered beta", f"IR {float(ir):+.3f} vs its own control, beta {float(beta):.2f}"

    if str(row.get("gate_deflated_sharpe") or "") == "fail":
        n = row.get("n_trials_effective")
        n = int(n) if pd.notna(n) else int(row.get("n_trials") or 1)
        return "multiple testing", f"DSR fail at {n} cumulative trials in this family"

    return "survived", "nothing in the ledger marks this one fake"


def main() -> None:
    led = load_ledger(LedgerRoot.canonical()).copy()
    led["arm"] = led["arm"].fillna("")
    print(
        f"ledger: {len(led)} rows — {int((led.verdict == 'PASS').sum())} PASS / "
        f"{int((led.verdict == 'REJECT').sum())} REJECT\n"
    )

    # the naive shop looks at the best row per research direction and asks only "is it big?"
    best = led.loc[led.groupby("family")["sharpe"].idxmax()]
    picks = best[best["sharpe"] >= NAIVE_SHARPE].sort_values("sharpe", ascending=False)
    print(f"A shop with NO gates, deploying the best row per family at Sharpe >= {NAIVE_SHARPE}:")
    print(f"  -> it would have deployed {len(picks)} of {led['family'].nunique()} directions\n")

    rows: list[dict[str, object]] = []
    print(f"{'family':30} {'Sharpe':>7}  {'why it is not what it looks like':<52} evidence")
    for _, r in picks.iterrows():
        cls, why = classify(r, led)
        rows.append(
            {
                "family": str(r["family"]),
                "exp_id": str(r["exp_id"]),
                "sharpe": round(float(r["sharpe"]), 4),
                "verdict": str(r["verdict"]),
                "class": cls,
                "evidence": why,
            }
        )
        print(f"{str(r['family'])[:30]:30} {float(r['sharpe']):7.3f}  {cls:<52} {why}")

    counts: dict[str, int] = {}
    for x in rows:
        counts[str(x["class"])] = counts.get(str(x["class"]), 0) + 1
    print("\nautopsy summary:")
    for cls, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {cls:20} {n:3d}")

    survived = [x for x in rows if x["class"] == "survived"]
    print(
        f"\n{len(survived)} of {len(picks)} naive picks are not marked fake by anything in the ledger."
    )
    for s in survived:
        print(
            f"    {s['family']} / {s['exp_id']}  Sharpe {s['sharpe']:+.3f}  (verdict {s['verdict']})"
        )

    # --- the other half: the PASSes are not 15 wins ---------------------------------------
    # The counterfactual above asks what the gates CAUGHT. The sharper question is what they
    # MISSED, and it is answerable the same way: a gate that never fired leaves a fingerprint.
    p = led[led["verdict"] == "PASS"].copy()
    no_span = int(p["ts_n_obs"].isna().sum())
    no_bench = int(p["benchmark_sharpe"].isna().sum())
    print(f"\n--- audit of the {len(p)} PASS rows ---")
    print(
        f"  {no_span}/{len(p)} record NO sample span   -> you cannot check if the sample could carry the claim"
    )
    print(f"  {no_bench}/{len(p)} declare NO benchmark    -> overlay_net_gain never ran on them")

    # the pattern already adjudicated REJECT elsewhere: an overlay family whose own un-overlaid
    # "raw" leg is its best row. Where the family declared a control this is caught; where it did
    # not, the same shape passes.
    escaped: list[dict[str, object]] = []
    for fam, g in p.groupby("family"):
        ids = g["exp_id"].astype(str)
        raw = g[ids.str.endswith("_raw")]
        if len(raw) and len(g) > 1 and float(raw["sharpe"].iloc[0]) >= float(g["sharpe"].max()):
            escaped.append(
                {
                    "family": str(fam),
                    "raw_sharpe": round(float(raw["sharpe"].iloc[0]), 4),
                    "best_overlay": round(float(g[~ids.str.endswith("_raw")]["sharpe"].max()), 4),
                    "declared_benchmark": bool(g["benchmark_sharpe"].notna().any()),
                }
            )
    if escaped:
        print("\n  families PASSing with the shape that is REJECTed elsewhere")
        print("  (the un-overlaid raw leg is the family's best row = it IS the control):")
        for e in escaped:
            print(
                f"    {e['family']!s:26} raw {e['raw_sharpe']:+.3f} beats overlays "
                f"{e['best_overlay']:+.3f}   benchmark declared: {e['declared_benchmark']}"
            )

    tiny = p[p["sharpe"] < 0.25]
    if len(tiny):
        print(f"\n  {len(tiny)} PASS rows have Sharpe < 0.25 — they cleared only because their")
        print("  benchmark was lower still:")
        for _, r in tiny.iterrows():
            print(
                f"    {r['exp_id']!s:40} {float(r['sharpe']):+.3f} vs bench "
                f"{float(r['benchmark_sharpe']):+.3f}"
            )

    OUT_JSON.write_text(
        json.dumps(
            {
                "generated": datetime.now(tz=UTC).isoformat(),
                "naive_sharpe": NAIVE_SHARPE,
                "n_families": int(led["family"].nunique()),
                "picks": rows,
                "summary": counts,
                "pass_audit": {
                    "n_pass": len(p),
                    "no_span": no_span,
                    "no_benchmark": no_bench,
                    "escaped_raw_beats_overlay": escaped,
                    "sharpe_below_0.25": len(tiny),
                },
            },
            indent=2,
            default=str,
        )
    )
    print(f"\nwrote {OUT_JSON}")


if __name__ == "__main__":
    main()
