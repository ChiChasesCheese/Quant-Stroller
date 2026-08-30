"""SIT paper reproduction — Hwang & Zohren (arXiv:2510.03129) on the official dataset.

Trains the Signature-Informed Transformer with the paper's exact protocol
(train 2000-2016 / val 2017-2019 / test 2020-2024, window 60, horizon 20,
per-pool hyper-parameters from ``runfile/test.sh``) and reports the official
metrics table next to the authors' own released results, plus an equal-weight
baseline on the same rebalance schedule. Optionally pushes the (seed-averaged)
out-of-sample weight track through ``run_experiment`` so the reproduction earns
a verdict from this repo's gates, not just the paper's metrics.

Usage (local or fornax; needs the ``ml`` extra for torch):

    uv run python research/sit_reproduction/reproduce.py --pool 30
    uv run python research/sit_reproduction/reproduce.py --pool 30 --gate --n-trials 1

    # fornax (GPU): see research/sit_reproduction/README.md for the tmux runbook
    PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/sit_reproduction/reproduce.py \
        --pool 30 --device cuda --out research/sit_reproduction

The official dataset (survivor-biased large-cap closes, 1999-2024 — see README
caveat) is auto-downloaded to ``research/data_cache/sit_full_dataset.csv``.

``sit/`` is a plain sibling package (no ``quant.sit`` — this whole tree moved out of
``src/`` in qs-6yyk.13, research code is untested-by-design). Smoke check that the
package still imports cleanly (torch-free layers only) after touching it:

    cd research/sit_reproduction && uv run python -c "import sit; print(sit.__all__)"
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sit.backtest import (
    collect_return_table,
    collect_weight_table,
    run_paper_backtest,
)
from sit.dataset import paper_splits
from sit.model import SITConfig
from sit.train import TrainConfig, predict_weights, train_sit

REPO = Path(__file__).resolve().parents[2]
DATA_CACHE = REPO / "research" / "data_cache" / "sit_full_dataset.csv"
LEDGER = REPO / "research" / "ledger"
DATA_URL = (
    "https://raw.githubusercontent.com/Yoontae6719/"
    "Signature-Informed-Transformer-For-Asset-Allocation/main/asset_data/full_dataset.csv"
)

WINDOW, HORIZON = 60, 20

# Per-pool hyper-parameters, verbatim from the official runfile/test.sh.
POOL_CONFIGS: dict[int, dict[str, int]] = {
    30: {"d_model": 8, "n_heads": 8, "num_layers": 1, "hidden_c": 64, "ff_dim": 64},
    40: {"d_model": 8, "n_heads": 4, "num_layers": 2, "hidden_c": 8, "ff_dim": 32},
    50: {"d_model": 8, "n_heads": 8, "num_layers": 2, "hidden_c": 64, "ff_dim": 8},
}

# The authors' released test metrics (results/*_test_metrics.csv, 3 runs per pool,
# temperature 1.3, cost 0) — the reproduction target corridor.
OFFICIAL_RESULTS: dict[int, list[dict[str, float]]] = {
    30: [
        {
            "Sharpe": 0.6117,
            "MaxDrawdown": 0.3365,
            "AnnualReturn": 0.1098,
            "FinalWealthFactor": 1.6799,
        },
        {
            "Sharpe": 0.5312,
            "MaxDrawdown": 0.3284,
            "AnnualReturn": 0.0873,
            "FinalWealthFactor": 1.5172,
        },
        {
            "Sharpe": 0.5060,
            "MaxDrawdown": 0.3595,
            "AnnualReturn": 0.0857,
            "FinalWealthFactor": 1.5061,
        },
    ],
    40: [
        {
            "Sharpe": 0.7201,
            "MaxDrawdown": 0.3587,
            "AnnualReturn": 0.1319,
            "FinalWealthFactor": 1.8531,
        },
        {
            "Sharpe": 0.6942,
            "MaxDrawdown": 0.3654,
            "AnnualReturn": 0.1309,
            "FinalWealthFactor": 1.8454,
        },
        {
            "Sharpe": 0.6007,
            "MaxDrawdown": 0.3593,
            "AnnualReturn": 0.1088,
            "FinalWealthFactor": 1.6723,
        },
    ],
    50: [
        {
            "Sharpe": 0.7363,
            "MaxDrawdown": 0.3221,
            "AnnualReturn": 0.1265,
            "FinalWealthFactor": 1.8102,
        },
        {
            "Sharpe": 0.7343,
            "MaxDrawdown": 0.3214,
            "AnnualReturn": 0.1285,
            "FinalWealthFactor": 1.8257,
        },
        {
            "Sharpe": 0.8438,
            "MaxDrawdown": 0.3380,
            "AnnualReturn": 0.1638,
            "FinalWealthFactor": 2.1286,
        },
    ],
}


def load_official_prices(pool: int, csv_path: Path | None = None) -> pd.DataFrame:
    """First ``pool`` columns of the official CSV, downloading it on first use."""
    path = csv_path or DATA_CACHE
    if not path.exists():
        import urllib.request

        path.parent.mkdir(parents=True, exist_ok=True)
        print(f"downloading official dataset -> {path}")
        urllib.request.urlretrieve(DATA_URL, path)
    frame = pd.read_csv(path, parse_dates=["Date"]).set_index("Date")
    return frame.iloc[:, :pool]


def load_market_prices(market: str, start: str, end: str, pool: int) -> pd.DataFrame:
    """Close panel from the repo's data plane (fornax raw); densest ``pool`` names kept."""
    from sit.dataset import prices_from_panels

    from quant.data.panel import ohlcv_panels

    panels = ohlcv_panels(market, start=start, end=end)
    prices = prices_from_panels(panels, min_coverage=1.0)
    if prices.shape[1] < pool:
        raise SystemExit(
            f"only {prices.shape[1]} fully-covered names in {market} panel, need {pool}"
        )
    return prices.iloc[:, :pool]


def run_seed(
    splits: tuple[Any, Any, Any, Any],
    pool: int,
    seed: int,
    epochs: int,
    device: str,
    cost_bps: float,
) -> dict[str, Any]:
    train, val, test, _ = splits
    model_cfg = SITConfig(n_assets=pool, **POOL_CONFIGS[pool])
    t0 = time.time()
    result = train_sit(
        train,
        val,
        model_cfg,
        TrainConfig(epochs=epochs, seed=seed, device=device),
        log=print,
    )
    weights = predict_weights(result.model, test, device=device)
    weight_table = collect_weight_table(test, weights)
    return_table = collect_return_table(test)
    bt = run_paper_backtest(weight_table, return_table, cost_bps=cost_bps)
    print(f"seed {seed}: {bt.metrics}")
    return {
        "seed": seed,
        "runtime_s": round(time.time() - t0, 1),
        "epochs_run": len(result.history),
        "best_val_cvar": result.best_val_loss,
        "metrics": bt.metrics,
        "weight_table": weight_table,
        "equity": bt.equity,
        "daily_weights": bt.daily_weights,
    }


def gate_track(daily_weights: pd.DataFrame, prices: pd.DataFrame, n_trials: int) -> dict[str, Any]:
    """Push the held OOS weight track through the repo's research gate."""
    from quant.experiment.harness import run_experiment

    close = prices.loc[
        (prices.index >= daily_weights.index.min()) & (prices.index <= daily_weights.index.max())
    ]

    def signal_fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        idx = bundle["close"].index
        return daily_weights.reindex(idx).fillna(0.0)

    res = run_experiment(
        signal_fn,
        {"close": close},
        family="sit",
        lookback=WINDOW,
        holding=HORIZON,
        n_trials=n_trials,
        ledger_root=LEDGER,
        market="us.stock",
        exp_id=f"sit_pool{daily_weights.shape[1]}",
        stack="book",
    )
    print(f"gate verdict: {res.verdict}  sharpe={res.sharpe:.2f}")
    return {
        "verdict": res.verdict,
        "sharpe": res.sharpe,
        "gates": [
            {"name": g.name, "severity": str(g.severity), "message": g.message} for g in res.gates
        ],
    }


def plot_equity(
    curves: dict[str, pd.Series],
    out_png: Path,
    title: str,
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(10, 5))
    for label, eq in curves.items():
        norm = eq / eq.iloc[0]
        style = {"linewidth": 2.0} if not label.startswith("seed") else {"alpha": 0.55}
        ax.plot(norm.index, norm.to_numpy(), label=label, **style)
    ax.set_title(title)
    ax.set_ylabel("wealth (x initial)")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_png, dpi=120)
    plt.close(fig)
    print(f"equity curves -> {out_png}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pool", type=int, default=30, choices=sorted(POOL_CONFIGS))
    parser.add_argument("--seeds", type=str, default="2023,2024,2025")
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--cost-bps", type=float, default=0.0, help="paper default is 0")
    parser.add_argument("--device", type=str, default="cpu")
    parser.add_argument("--csv", type=Path, default=None, help="path to full_dataset.csv")
    parser.add_argument("--market", type=str, default=None, help="e.g. us.stock (fornax panel)")
    parser.add_argument("--start", type=str, default="1999-12-01")
    parser.add_argument("--end", type=str, default="2024-12-31")
    parser.add_argument("--gate", action="store_true", help="run_experiment on the OOS track")
    parser.add_argument("--n-trials", type=int, default=1, help="honest trial count for the gate")
    parser.add_argument(
        "--gate-weights",
        type=Path,
        default=None,
        help="skip training: gate a saved *_mean_weights.csv (from a previous run)",
    )
    parser.add_argument("--out", type=Path, default=REPO / "research" / "sit_reproduction")
    args = parser.parse_args()

    if args.gate_weights is not None:
        weights = pd.read_csv(args.gate_weights, index_col=0, parse_dates=True)
        prices = (
            load_market_prices(args.market, args.start, args.end, args.pool)
            if args.market
            else load_official_prices(args.pool, args.csv)
        )
        gate_track(weights, prices, args.n_trials)
        return

    seeds = [int(s) for s in args.seeds.split(",") if s]
    if args.market:
        prices = load_market_prices(args.market, args.start, args.end, args.pool)
        data_tag = args.market
    else:
        prices = load_official_prices(args.pool, args.csv)
        data_tag = "official"
    print(f"data: {data_tag}  {prices.shape[0]} days x {prices.shape[1]} assets")

    splits = paper_splits(prices, WINDOW, HORIZON)
    train, val, test, _ = splits
    print(f"samples: train={train.n_samples} val={val.n_samples} test={test.n_samples}")

    runs = [
        run_seed(splits, args.pool, seed, args.epochs, args.device, args.cost_bps) for seed in seeds
    ]

    # Equal-weight baseline on the same dates / schedule / cost model.
    return_table = collect_return_table(test)
    ew = pd.DataFrame(1.0 / args.pool, index=return_table.index, columns=return_table.columns)
    ew_bt = run_paper_backtest(ew, return_table, cost_bps=args.cost_bps)
    print(f"equal-weight baseline: {ew_bt.metrics}")

    # Seed-averaged weights = the deployable book (and the gate target).
    mean_weights = sum(r["weight_table"] for r in runs) / len(runs)
    mean_bt = run_paper_backtest(mean_weights, return_table, cost_bps=args.cost_bps)
    print(f"seed-mean ensemble: {mean_bt.metrics}")

    gate_result = None
    if args.gate:
        gate_result = gate_track(mean_bt.daily_weights, prices, args.n_trials)

    args.out.mkdir(parents=True, exist_ok=True)
    tag = f"pool{args.pool}_{data_tag.replace('.', '_')}"
    # Held daily weights of the seed-mean book — the input for a later --gate-weights run.
    mean_bt.daily_weights.to_csv(args.out / f"{tag}_mean_weights.csv")
    curves = {f"seed {r['seed']}": r["equity"] for r in runs}
    curves["seed-mean"] = mean_bt.equity
    curves["equal-weight"] = ew_bt.equity
    plot_equity(
        curves,
        args.out / f"{tag}_equity.png",
        f"SIT reproduction — pool {args.pool} ({data_tag}), test 2020-2024, "
        f"cost {args.cost_bps:g} bps",
    )

    sharpe_mean = float(np.mean([r["metrics"]["Sharpe"] for r in runs]))
    official = OFFICIAL_RESULTS.get(args.pool, []) if data_tag == "official" else []
    payload = {
        "paper": "arXiv:2510.03129 (Hwang & Zohren, Signature-Informed Transformer)",
        "data": data_tag,
        "pool": args.pool,
        "window": WINDOW,
        "horizon": HORIZON,
        "cost_bps": args.cost_bps,
        "seeds": seeds,
        "rebalance": "every 20 trading days (official cadence)",
        "runs": [
            {k: r[k] for k in ("seed", "runtime_s", "epochs_run", "best_val_cvar", "metrics")}
            for r in runs
        ],
        "sharpe_mean": sharpe_mean,
        "seed_mean_ensemble": mean_bt.metrics,
        "equal_weight_baseline": ew_bt.metrics,
        "official_reference": official,
        "official_sharpe_mean": (
            float(np.mean([m["Sharpe"] for m in official])) if official else None
        ),
        "gate": gate_result,
        "generated_utc": pd.Timestamp.utcnow().isoformat(),
    }
    out_json = args.out / f"{tag}_results.json"
    out_json.write_text(json.dumps(payload, indent=2, default=str))
    print(f"results -> {out_json}")
    print(
        f"\nSUMMARY pool={args.pool} data={data_tag}: "
        f"repro Sharpe mean {sharpe_mean:.3f} over {len(seeds)} seeds"
        + (f" | official mean {payload['official_sharpe_mean']:.3f}" if official else "")
        + f" | EW baseline {ew_bt.metrics['Sharpe']:.3f}"
    )


if __name__ == "__main__":
    main()
