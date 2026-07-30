"""Turn the experiment ledger into a *decision* table: what would each REJECT have needed?

Usage
-----
    PYTHONPATH=src python research/dsr_frontier_scan.py [--oos-years 13.0] [--json out.json]

Why this exists
---------------
353 of the ledger's 384 verdicts are REJECT, and 331 of those died on one gate:
``deflated_sharpe``. "Died on DSR" is not a mechanism — it is a *statistical* verdict that mixes
three very different situations, and treating them alike is how a research programme wastes years:

* **sample-bound** — the measured Sharpe would clear the gate on a longer record. The signal was
  never really tested; the window was too short. Re-run on maximum history.
* **discipline-bound** — it would clear at one pre-registered hypothesis, but not at the number of
  variants actually searched. The signal was drowned in its own search. Re-run pre-registered.
* **signal-bound** — even a single honest look on all available history could not certify it.
  This one needs a different mechanism, not another sweep.

The classifier is :func:`quant.experiment.stats.minimum_gate_length` — the exact inverse of the
gate for sample length. (Not ``minimum_backtest_length``: that is the 2014 closed form, which
understates this repo's gate by 2.4x-17x.)

Honesty notes
-------------
* ``n_trials`` is read from the ledger as recorded. Where a family logged its search honestly
  (``vault_tsfresh`` at 386) the verdict here is correspondingly harsh — that is the point.
* The OOS record length is **not stored** for 374/384 historical rows, so ``--oos-years`` is an
  assumption, printed with the output. Rows written after qs-qqk carry ``oos_n_bars`` and the
  scan uses it when present rather than the assumption.
* This script *reclassifies existing verdicts*; it certifies nothing and writes no ledger rows.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.stats import minimum_gate_length

# The daily calendar each market's Sharpe was annualized on (config/markets/*.yaml -> calendar).
_PPY = {"us.stock": 252, "cn.stock": 242, "crypto.spot": 365, "crypto.perp": 365, "fx.spot": 252}


def load_ledger(root: str | None = None) -> pd.DataFrame:
    """Every ledger parquet as one frame. Default root honours ``$QUANT_LEDGER``."""
    base = root or os.environ.get("QUANT_LEDGER") or os.path.expanduser("~/.quant/ledger")
    files = sorted(glob.glob(os.path.join(base, "*.parquet")))
    if not files:
        raise SystemExit(f"no ledger parquet under {base} — set $QUANT_LEDGER")
    return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)


def _ppy(market: object) -> int:
    return _PPY.get(str(market).strip(), 252)


def classify(
    sharpe: float, n_trials: int, available_obs: float, ppy: int
) -> tuple[str, float, float]:
    """``(verdict_class, years_needed_as_searched, years_needed_pre_registered)``.

    ``inf`` years means no record length within a human career certifies this Sharpe at that
    trial count — the honest reading of a "we just need more data" claim.
    """
    as_searched = minimum_gate_length(max(int(n_trials), 1), sharpe, periods_per_year=ppy) / ppy
    pre_reg = minimum_gate_length(1, sharpe, periods_per_year=ppy) / ppy
    have = available_obs / ppy
    if as_searched <= have:
        return "sample-bound", as_searched, pre_reg
    if pre_reg <= have:
        return "discipline-bound", as_searched, pre_reg
    return "signal-bound", as_searched, pre_reg


def scan(df: pd.DataFrame, *, oos_years: float) -> pd.DataFrame:
    """One row per family: its best run, and what that run would have needed to pass."""
    rows = []
    for family, grp in df.groupby("family"):
        best = grp.loc[grp.sharpe.idxmax()]
        ppy = _ppy(best.get("market"))
        # Prefer the recorded OOS length; fall back to the caller's assumption.
        recorded = best.get("oos_n_bars")
        available_obs = (
            float(recorded)
            if recorded is not None and pd.notna(recorded)
            else float(oos_years * ppy)
        )
        # Charge the family's cumulative search, not one run's local budget.
        cum_trials = int(
            pd.to_numeric(grp.get("n_trials_effective", grp.n_trials), errors="coerce")
            .fillna(grp.n_trials)
            .max()
        )
        klass, as_searched, pre_reg = classify(float(best.sharpe), cum_trials, available_obs, ppy)
        rows.append(
            {
                "family": family,
                "market": str(best.get("market") or ""),
                "verdict": best.verdict,
                "sharpe": float(best.sharpe),
                "cum_trials": cum_trials,
                "n_runs": len(grp),
                "years_have": available_obs / ppy,
                "years_needed": as_searched,
                "years_needed_prereg": pre_reg,
                "class": klass,
                "recorded_oos": bool(recorded is not None and pd.notna(recorded)),
            }
        )
    out = pd.DataFrame(rows)
    order = {"sample-bound": 0, "discipline-bound": 1, "signal-bound": 2}
    out["_o"] = out["class"].map(order)
    return out.sort_values(["_o", "sharpe"], ascending=[True, False]).drop(columns="_o")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--oos-years",
        type=float,
        default=13.0,
        help="assumed OOS record length for rows that do not record one (default 13.0: the "
        "purged-CV OOS slice of a 2004-2026 US daily panel)",
    )
    ap.add_argument("--json", type=Path, default=None, help="also write the table as JSON")
    ap.add_argument("--ledger", default=None, help="ledger root (default $QUANT_LEDGER)")
    args = ap.parse_args()

    df = load_ledger(args.ledger)
    table = scan(df, oos_years=args.oos_years)
    rejects = table[table.verdict == "REJECT"]

    print(f"ledger rows={len(df)}  families={len(table)}  assumed OOS={args.oos_years:.1f}y")
    print(
        f"recorded OOS length available for {int(table.recorded_oos.sum())}/{len(table)} families"
    )
    print("\n=== REJECT families by what they actually lacked ===")
    counts = rejects["class"].value_counts()
    for klass in ("sample-bound", "discipline-bound", "signal-bound"):
        print(f"  {klass:18s} {int(counts.get(klass, 0)):3d}")

    with pd.option_context("display.width", 220, "display.max_rows", 200):
        cols = [
            "family",
            "market",
            "sharpe",
            "cum_trials",
            "years_have",
            "years_needed",
            "years_needed_prereg",
            "class",
        ]
        print("\n=== sample-bound: the window was too short, not the signal too weak ===")
        print(rejects[rejects["class"] == "sample-bound"][cols].to_string(index=False))
        print("\n=== discipline-bound: would pass pre-registered, drowned by its own search ===")
        db = rejects[rejects["class"] == "discipline-bound"]
        print(db[cols].head(20).to_string(index=False))
        if len(db) > 20:
            print(f"  ... {len(db) - 20} more")
        print("\n=== signal-bound (top 10 by Sharpe): needs a different mechanism ===")
        sb = rejects[rejects["class"] == "signal-bound"]
        print(sb[cols].head(10).to_string(index=False))
        print(f"  ... {max(len(sb) - 10, 0)} more")

    finite = rejects[np.isfinite(rejects.years_needed_prereg)]
    if len(finite):
        print(
            "\nCost of search, measured: the median REJECT family needs "
            f"{finite.years_needed_prereg.median():.1f}y pre-registered vs "
            f"{finite.years_needed.median():.1f}y as actually searched "
            f"({finite.years_needed.median() / max(finite.years_needed_prereg.median(), 1e-9):.1f}x)."
        )
    if args.json:
        args.json.write_text(json.dumps(table.to_dict(orient="records"), indent=2, default=str))
        print(f"\nwrote {args.json}")


if __name__ == "__main__":
    main()
