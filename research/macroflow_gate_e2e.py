"""macroflow ML timing legs through the gated harness — the ledger verdict (spec 2026-08-23).

The rolling-OOS study (``quant macroflow train``) reports statistical metrics; a verdict needs
the four gates. This script turns each model's OOS prediction for a *tradeable* target into a
long/flat timing leg on that asset and runs it against the buy-and-hold control.

Honest ``n_trials`` = every (model, target) pair the study fitted — 21 in the reference run —
because the legs shown here were selected from that same search, not proposed independently.

Predictions come from the committed run artifacts (``artifacts/macroflow/<run>/preds.parquet``);
prices from the committed macro store. Nothing here refits a model.

Usage:  uv run python research/macroflow_gate_e2e.py [--run-id local_cpu_20260823]
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.macroflow.signals import timing_weights

# target -> the asset whose price the leg trades
TRADEABLE = {"spx": "SPX", "btc_vs_spx": "BTC", "em_vs_us": "EEM"}
START = datetime(2003, 1, 1, tzinfo=UTC)


def _prices(assets: list[str]) -> pd.DataFrame:
    store = MacroStore(root="market_data/macro")
    panel = macro_panel(assets, START, datetime.now(tz=UTC), store=store, offline=True)
    return panel.ffill().dropna()


def buy_hold(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]
    return pd.DataFrame(1.0, index=close.index, columns=close.columns)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifacts", default="artifacts/macroflow")
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--ledger", default=None, help="ledger root (default: canonical)")
    args = ap.parse_args()

    root = Path(args.artifacts)
    run_id = args.run_id or json.loads((root / "latest.json").read_text())["run_id"]
    run_dir = root / run_id
    preds = pd.read_parquet(run_dir / "preds.parquet")
    summary = json.loads((run_dir / "metrics.json").read_text())
    n_trials = int(summary["config"]["n_trials"])
    ledger = LedgerRoot.scratch(args.ledger) if args.ledger else LedgerRoot.canonical()

    print(f"run {run_id}: {len(preds.columns)} prediction columns, honest n_trials={n_trials}")
    rows = []
    for asset in sorted(set(TRADEABLE.values())):
        prices = _prices([asset])
        if prices.empty:
            print(f"{asset}: no committed prices — skipped")
            continue
        bundle = {"close": prices[[asset]]}
        control = run_experiment(
            buy_hold,
            bundle,
            family="macroflow_ml_timing",
            arm="control",
            lookback=21,
            holding=1,
            n_trials=n_trials,
            ledger_root=ledger,
            stack="alpha",
            exp_id=f"macroflow_bh_{asset.lower()}",
        )
        print(f"{'buy_hold':22s} {asset:5s} {control.verdict:7s} Sharpe {control.sharpe:+.2f}")
        rows.append(("buy_hold", asset, control))

        for col in preds.columns:
            model, target = str(col).split("|")
            if TRADEABLE.get(target) != asset:
                continue
            weights = timing_weights(preds[col], asset=asset, index=pd.DatetimeIndex(prices.index))
            scored = weights.dropna()
            if scored[asset].abs().sum() < 50:
                print(f"{model}|{target}: fewer than 50 long days — skipped")
                continue
            res = run_experiment(
                lambda b, w=weights: w.reindex(b["close"].index).fillna(0.0),
                bundle,
                family="macroflow_ml_timing",
                arm="strategy",
                benchmark=buy_hold,
                lookback=21,
                holding=1,
                n_trials=n_trials,
                ledger_root=ledger,
                stack="alpha",
                exp_id=f"macroflow_{model}_{target}",
            )
            print(
                f"{model + '|' + target:22s} {asset:5s} {res.verdict:7s} "
                f"Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:+.1%}"
            )
            rows.append((f"{model}|{target}", asset, res))

    passed = [r for _, _, r in rows if r.verdict == "PASS"]
    print(f"\n{len(passed)}/{len(rows)} PASS at n_trials={n_trials}")
    print("REJECT is the deliverable: macro state is a volatility law, not a return timer.")


if __name__ == "__main__":
    main()
