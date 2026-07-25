"""qs-6d25 — stage-(d) scale-correct re-adjudication (US SP500 PIT).

Replaces the withdrawn qs-5cu stage-(d) numbers. Those Sharpes were produced under
``risk_aversion=1.0`` against daily Σ (corner solutions: 2-8 names held); the
"Clarabel numerical fragility" read was a misdiagnosis (fixed in qs-5qi).

This script ONLY re-runs stage (d) — it does NOT re-charge gate ``n_trials`` or
rewrite family ledger verdicts. Gate REJECT(weak-lead) for C8/C7/C3 stands; only
the construction-stress table is refreshed.

Gamma grid:
  * 1.0 — reproduce the corner regime (control)
  * 1e4, 1e5 — scale-correct band cited by the audit
  * auto_scale — ``auto_scale_risk_aversion=True`` (kappa→1 boundary)

Usage (fornax; needs EODHD raw lake):
    cd ~/workspace/zc/quant && PYTHONPATH=src ~/miniconda3/envs/zc/bin/python \\
        research/scout_gate_stage_d_qs6d25.py \\
        --out research/scout_gate_qs6d25_stage_d.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scout_gate_beta_neutral import CAPS, stage_d
from scout_gate_stack_e2e import build_data

CANDIDATES = ("c8_52w_high", "c7_bab", "c3_lowvol")
# (label, risk_aversion, auto_scale)
GAMMA_GRID: tuple[tuple[str, float, bool], ...] = (
    ("gamma_1", 1.0, False),
    ("gamma_1e4", 1e4, False),
    ("gamma_1e5", 1e5, False),
    ("auto_scale", 1.0, True),
)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", default="2010-01-01")
    ap.add_argument("--end", default=None)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument(
        "--only",
        default=None,
        help="comma list of candidate keys (default: all three)",
    )
    ap.add_argument(
        "--gammas",
        default="gamma_1,gamma_1e4,gamma_1e5,auto_scale",
        help="comma list of gamma labels from the grid",
    )
    args = ap.parse_args()

    np.random.seed(0)
    data, audit_note = build_data(args.start, args.end)
    bundle = {"close": data["close"], "volume": data["volume"]}
    close = data["close"]
    print(
        f"[data] us.stock PIT {close.shape[0]}d x {close.shape[1]} names "
        f"({close.index[0].date()} -> {close.index[-1].date()})",
        flush=True,
    )

    todo = [k for k in CANDIDATES if not args.only or k in args.only.split(",")]
    want = {g.strip() for g in args.gammas.split(",") if g.strip()}
    grid = [row for row in GAMMA_GRID if row[0] in want]
    if not grid:
        raise SystemExit(f"no gammas selected from {args.gammas!r}")

    results: dict[str, Any] = {
        "campaign": "qs-6d25 stage-(d) scale-correct re-adjudication",
        "corrects": "qs-5cu stage (d) numbers + Clarabel-fragility narrative",
        "not_a_verdict": (
            "stage (d) is full-sample construction stress; gate REJECT for C8/C7/C3 "
            "from qs-5cu stand. No new ledger rows; n_trials not re-charged here."
        ),
        "cost_profile": "us.stock / central",
        "universe": (
            "SP500 PIT members (EODHD lake incl. delisted -> survivorship-free), "
            "liquidity_mask ADV>=5M USD 21d causal (via build_data)"
        ),
        "span": [str(close.index[0].date()), str(close.index[-1].date())],
        "manual_audit": audit_note,
        "gamma_grid": [
            {"label": lab, "risk_aversion": g, "auto_scale_risk_aversion": auto}
            for lab, g, auto in grid
        ],
        "candidates": {},
    }

    # Corner-regime WARNs are expected at gamma=1; keep stdout readable.
    warnings.filterwarnings(
        "ignore",
        message=r"constrained_mean_variance: risk_aversion=.*",
        category=UserWarning,
    )

    for cand in todo:
        cand_out: dict[str, Any] = {}
        for label, gamma, auto in grid:
            t0 = time.time()
            print(
                f"[{cand}/{label}] stage_d risk_aversion={gamma} auto_scale={auto} ...",
                flush=True,
            )
            sd = stage_d(
                bundle,
                cand,
                cap=CAPS[-1],
                risk_aversion=gamma,
                auto_scale_risk_aversion=auto,
            )
            cand_out[label] = sd
            tau = sd.get("tau_1.0") or sd.get("tau_None") or {}
            print(
                f"[{cand}/{label}] failed_solves={sd.get('failed_solves')} "
                f"tau_1.0 net_sr={tau.get('net_sharpe')} "
                f"median_n_held={tau.get('median_n_held')} "
                f"[{time.time() - t0:.0f}s]",
                flush=True,
            )
        results["candidates"][cand] = cand_out

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2, default=str))
    print(f"\n[done] wrote {args.out}", flush=True)


if __name__ == "__main__":
    main()
