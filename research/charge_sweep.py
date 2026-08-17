"""qs-ijga: how much of a REJECT is the factors, and how much is the accounting?

Re-gates ONE already-built factor at several trial charges. The return stream is identical
across runs — the only thing that varies is what the campaign is charged — so the spread in
``dsr_prob`` is a clean read of what the bookkeeping alone is worth. Comparing a synthesis arm
against a separately-run single-factor arm would confound this with "different factors".

The charges worth asking about, taken from the real ledger:

* ``1``    — aggregation with nothing tuned (``charge_synthesis(grid=1)``)
* ``154``  — the ta pool as ``library_battery`` charges it (77 indicators x 2 directions)
* ``2310`` — what ``tabat_cn``'s 15th run actually paid, once ``family_history`` had
  accumulated the family's past campaigns. Same factor, later slot, higher bar.

Usage:

    uv run python research/charge_sweep.py --factor-id synth_us_ta_equalweight
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.optimize import brentq

from quant.data.baseline import load_us_stock_panels
from quant.experiment.stats import expected_max_sharpe, probabilistic_sharpe_ratio
from quant.experiment.vault_gate import gate_vault_factor

ROOT = Path(__file__).resolve().parents[1]
CHARGES = (1, 2, 5, 20, 77, 154, 308, 770, 2310)


def required_sharpe(charge: int, n_obs: int, *, target: float = 0.95) -> float:
    """The lowest annualised Sharpe that clears the DSR gate at this charge.

    Inverts the gate rather than reporting a probability, because a probability answers "did
    this one factor pass" while the hurdle answers the question that actually drives research
    planning: what does the accounting demand before anything can pass. Assumes a Gaussian
    return stream (skew 0, kurtosis 3) and the analytic null dispersion — the same defaults
    ``_dsr_prob_detail`` falls back to when no realized trials spread is available."""
    null_std = float(np.sqrt(252.0 / n_obs))
    benchmark = expected_max_sharpe(charge, null_std)
    return float(
        brentq(
            lambda sr: probabilistic_sharpe_ratio(sr, n_obs, benchmark, 0.0, 3.0) - target,
            benchmark,
            benchmark + 5.0,
        )
    )


def analytic_table(n_obs_options: tuple[int, ...]) -> list[dict[str, object]]:
    rows = []
    for charge in CHARGES:
        row: dict[str, object] = {"charge": charge}
        for n in n_obs_options:
            row[f"required_sharpe_n{n}"] = round(required_sharpe(charge, n), 3)
        rows.append(row)
    return rows


def run_analytic(n_obs_options: tuple[int, ...]) -> list[dict[str, object]]:
    rows = analytic_table(n_obs_options)
    head = "".join(f"{'n=' + str(n):>14}" for n in n_obs_options)
    print(f"DSR 闸(prob>=0.95)所需最低年化 Sharpe\n{'charge':>7}{head}")
    for r in rows:
        cells = "".join(f"{r[f'required_sharpe_n{n}']:>14.3f}" for n in n_obs_options)
        print(f"{r['charge']:>7}{cells}")
    base = rows[0]
    for n in n_obs_options:
        k = f"required_sharpe_n{n}"
        span = float(rows[-1][k]) - float(base[k])  # type: ignore[arg-type]
        print(
            f"n={n}: charge 2310 -> 1 把门槛从 {rows[-1][k]} 降到 {base[k]}(值 {span:.3f} 个 Sharpe)"
        )
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--factor-id", default="synth_us_ta_equalweight")
    ap.add_argument("--market", default="us.stock")
    ap.add_argument("--holding", type=int, default=21)
    ap.add_argument("--frac", type=float, default=0.2)
    ap.add_argument("--lookback", type=int, default=5)
    ap.add_argument(
        "--analytic",
        action="store_true",
        help="invert the gate instead of re-running one factor: what Sharpe each charge demands",
    )
    args = ap.parse_args()

    if args.analytic:
        rows = run_analytic((2500, 1500))
        out = ROOT / "research" / "logs" / "charge_sweep_analytic.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        print(f"\nsaved {out}")
        return

    panels = load_us_stock_panels()
    close = panels["close"]
    rows = []
    for charge in CHARGES:
        # A throwaway ledger per charge: this sweep is a measurement of the gate, not a set of
        # new campaigns, and writing six rows for one return stream would corrupt the family
        # history that the real accounting depends on.
        sink = ROOT / "research" / "logs" / f"_charge_sweep_{charge}"
        sink.mkdir(parents=True, exist_ok=True)
        res = gate_vault_factor(
            args.factor_id,
            {"close": close},
            ledger_root=sink,
            lookback=args.lookback,
            holding=args.holding,
            frac=args.frac,
            long_short=True,
            n_trials=charge,
            family=f"charge_sweep_{charge}",
            market=args.market,
            exp_id=f"{args.factor_id}__charge{charge}",
            persist_strategy=False,
        )
        dsr = res.detail.get("deflated_sharpe")
        detail = dsr.detail if dsr is not None and hasattr(dsr, "detail") else {}
        rows.append(
            {
                "charge": charge,
                "verdict": res.verdict,
                "sharpe": round(float(res.sharpe), 4),
                "dsr_prob": detail.get("prob"),
                "benchmark_sr": detail.get("benchmark_sr"),
                "dsr_gate": getattr(dsr.severity, "value", None) if dsr is not None else None,
            }
        )
        print(json.dumps(rows[-1]), flush=True)

    print("\ncharge   verdict   sharpe   dsr_prob   benchmark_sr")
    for r in rows:
        prob = r["dsr_prob"]
        bench = r["benchmark_sr"]
        print(
            f"{r['charge']:>6}   {r['verdict']:<7}  {r['sharpe']:>6.3f}   "
            f"{prob if prob is None else f'{prob:.4f}':>8}   "
            f"{bench if bench is None else f'{bench:.3f}':>8}"
        )
    out = ROOT / "research" / "logs" / f"charge_sweep_{args.factor_id}.json"
    out.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main()
