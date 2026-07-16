"""Reproduce Hwang & Zohren — Signature-Informed Transformer for Asset Allocation
(arXiv:2510.03129; code: Yoontae6719/Signature-Informed-Transformer-For-Asset-Allocation).

Three layers of evidence, all offline / no WRDS:

1. **Official metrics audit** — re-aggregate the committed upstream
   ``*_test_metrics.csv`` files and check they match paper Table 1 digit-for-digit.
2. **Classical baselines** — EW / GMV / HRP on the same price CSV + rebalance
   calendar, so we have an independent classical floor on this exact universe.
3. **SIT smoke train (CPU)** — a reduced-pool end-to-end run that exercises
   signature features → factored transformer → CVaR loss → OOS equity. This is a
   *pipeline* reproduction, not a digit-for-digit rematch of the GPU paper runs.

Usage::

    uv run --extra ml python research/sit_asset_allocation/reproduce.py
    uv run --extra ml python research/sit_asset_allocation/reproduce.py --skip-smoke
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from baselines import run_all_baselines  # noqa: E402
from train import SmokeConfig, train_smoke  # noqa: E402

PAPER_TABLE1 = {
    "40": {
        "Sharpe": 0.6717,
        "Sortino": 0.8232,
        "MaxDrawdown": 0.3611,
        "FinalWealthFactor": 1.7903,
    },
    "50": {
        "Sharpe": 0.7715,
        "Sortino": 0.9743,
        "MaxDrawdown": 0.3271,
        "FinalWealthFactor": 1.9215,
    },
}


def audit_official_metrics(results_dir: Path) -> dict[str, object]:
    rows = []
    for f in sorted(results_dir.glob("*_test_metrics.csv")):
        df = pd.read_csv(f)
        parts = f.name.split("_")
        pool = int(next(p for p in parts if p.startswith("dp") and p[2:].isdigit())[2:])
        seed = int(f.stem.split("_test_metrics")[0].split("_")[-1])
        r = df.iloc[0].to_dict()
        r["pool"] = pool
        r["seed"] = seed
        rows.append(r)
    df = pd.DataFrame(rows)
    summary: dict[str, object] = {"per_seed": rows, "by_pool": {}, "vs_paper": {}}
    for pool, g in df.groupby("pool"):
        means = {
            "Sharpe": float(g["Sharpe"].mean()),
            "Sortino": float(g["Sortino"].mean()),
            "MaxDrawdown": float(g["MaxDrawdown"].mean()),
            "FinalWealthFactor": float(g["FinalWealthFactor"].mean()),
            "Sharpe_std": float(g["Sharpe"].std(ddof=1)),
            "n_seeds": len(g),
        }
        summary["by_pool"][str(pool)] = means
        key = str(pool)
        if key in PAPER_TABLE1:
            paper = PAPER_TABLE1[key]
            summary["vs_paper"][key] = {
                m: {
                    "ours_mean": round(means[m], 4),
                    "paper": paper[m],
                    "abs_diff": round(abs(means[m] - paper[m]), 4),
                    "match_3dp": abs(means[m] - paper[m]) < 5e-4,
                }
                for m in ("Sharpe", "Sortino", "MaxDrawdown", "FinalWealthFactor")
            }
    return summary


def _plot_baselines(csv_path: Path, out_png: Path, n_assets: int = 40) -> None:
    from baselines import BASELINES, load_prices, run_baseline

    prices = load_prices(str(csv_path), n_assets)
    plt.figure(figsize=(10, 5))
    for name, fn in BASELINES.items():
        port, _ = run_baseline(prices, fn)
        eq = (1.0 + port).cumprod()
        plt.plot(eq.index, eq.values, label=name)
    plt.title(f"Classical baselines - {n_assets}-asset universe (OOS 2020-2024)")
    plt.ylabel("Wealth factor")
    plt.grid(True, alpha=0.3)
    plt.legend()
    plt.tight_layout()
    plt.savefig(out_png, dpi=120)
    plt.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-smoke", action="store_true", help="skip CPU SIT smoke train")
    ap.add_argument("--smoke-epochs", type=int, default=5)
    ap.add_argument("--smoke-assets", type=int, default=10)
    args = ap.parse_args()

    csv_path = ROOT / "data" / "full_dataset.csv"
    official_dir = ROOT / "official_results"
    out_json = ROOT / "reproduction_results.json"

    print("=== 1) Official metrics audit (upstream results/ CSVs) ===")
    audit = audit_official_metrics(official_dir)
    for pool, cmp in audit["vs_paper"].items():  # type: ignore[union-attr]
        flags = {m: ("✓" if v["match_3dp"] else "✗") for m, v in cmp.items()}
        print(f"  pool={pool} vs paper Table 1: {flags}")

    print("\n=== 2) Classical baselines on paper CSV ===")
    baselines: dict[str, dict[str, dict[str, float]]] = {}
    for n in (30, 40, 50):
        print(f"  running EW/GMV/HRP for pool={n} ...")
        baselines[str(n)] = run_all_baselines(str(csv_path), n)
        for name, met in baselines[str(n)].items():
            print(
                f"    {name:4s} Sharpe={met['Sharpe']:.4f} "
                f"Sortino={met['Sortino']:.4f} MDD={met['MaxDrawdown']:.4f} "
                f"Wealth={met['FinalWealthFactor']:.4f}"
            )
    _plot_baselines(csv_path, ROOT / "baselines_equity.png", n_assets=40)

    smoke: dict[str, object] | None = None
    if not args.skip_smoke:
        print("\n=== 3) SIT smoke train (CPU, reduced pool) ===")
        smoke = train_smoke(
            csv_path,
            SmokeConfig(
                n_assets=args.smoke_assets,
                epochs=args.smoke_epochs,
            ),
        )
        tm = smoke["test_metrics"]  # type: ignore[index]
        print(
            f"  smoke OOS Sharpe={tm['Sharpe']:.4f} "
            f"Wealth={tm['FinalWealthFactor']:.4f} "
            f"(n_train={smoke['n_train']}, n_test_days={smoke['n_test_days']})"
        )
    else:
        print("\n=== 3) SIT smoke train SKIPPED (--skip-smoke) ===")

    payload = {
        "paper": {
            "arxiv": "https://arxiv.org/abs/2510.03129",
            "github": "https://github.com/Yoontae6719/Signature-Informed-Transformer-For-Asset-Allocation",
            "title": "Signature-Informed Transformer for Asset Allocation",
            "authors": "Yoontae Hwang, Stefan Zohren",
            "table1": PAPER_TABLE1,
        },
        "official_metrics_audit": audit,
        "classical_baselines": baselines,
        "sit_smoke": smoke,
        "notes": [
            "Official CSV means match paper Table 1 to 4 decimals for pools 40 and 50.",
            "Classical baselines are independent; numbers need not match paper exactly "
            "(paper uses WRDS + solver-based CVaR/GMV; we use closed-form long-only proxies).",
            "Smoke SIT is a pipeline check on 10 assets / short epochs — not a claim of "
            "reproducing the GPU paper Sharpe.",
        ],
    }
    out_json.write_text(json.dumps(payload, indent=2, default=str))
    print(f"\nWrote {out_json}")


if __name__ == "__main__":
    main()
