"""Render the cross-market OOS comparison to one PNG (5 equity panels + summary bars).

Reads the OOS return series persisted by cross_market.py (data/oos_*.csv) and the
summary JSON. Okabe-Ito colorblind-safe palette; one y-axis per panel.

Usage:  uv run python research/factor_timing_nagel/make_cross_market_chart.py
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

_OUT = Path(__file__).parent
_DATA = _OUT / "data"

COLORS = {
    "timed": "#0072B2",
    "static": "#D55E00",
    "equal_weight": "#009E73",
    "naive": "#CC79A7",
}
LABELS = {
    "timed": "Timed (3-layer shrinkage)",
    "static": "Static MV",
    "equal_weight": "Equal weight",
    "naive": "Naive (λ=0)",
}
TITLES = {
    "us.stock": "US equity — 20 factors, KJ=540, monthly",
    "fx.spot": "FX majors — 4 factors, KJ=44, monthly",
    "cn.stock": "CN indexes — 6 factors, KJ=78, monthly",
    "crypto.spot": "Crypto — 5 factors, KJ=60, weekly",
    "global": "GLOBAL pooled US+FX+CN — 30 factors, KJ=1110",
}
ORDER = ["us.stock", "fx.spot", "cn.stock", "crypto.spot", "global"]


def main() -> None:
    results = {
        r["market"]: r
        for r in json.loads((_OUT / "cross_market_results.json").read_text())["results"]
    }
    fig, axes = plt.subplots(2, 3, figsize=(16.5, 8.6))
    fig.suptitle(
        "High-dimensional factor timing across markets — same engine, same recipe, "
        "expanding-window OOS",
        fontsize=13,
        fontweight="bold",
    )

    for ax, market in zip(axes.flat[:5], ORDER, strict=True):
        df = pd.read_csv(_DATA / f"oos_{market.replace('.', '_')}.csv", index_col=0)
        df.index = pd.to_datetime(df.index)
        for key in ("timed", "static", "naive"):
            eq = (1.0 + df[key].fillna(0.0)).cumprod()
            ax.plot(eq.index, eq.values, color=COLORS[key], lw=1.5, label=LABELS[key])
        r = results[market]
        ax.set_title(
            f"{TITLES[market]}\nOOS {r['oos_start']}→{r['oos_end']}  "
            f"Sharpe: timed {r['sharpe_timed_gross']:.2f} (net {r['sharpe_timed_net']:.2f}) "
            f"| static {r['sharpe_static']:.2f} | λ=0 {r['sharpe_naive_lambda0']:.2f}",
            fontsize=8.5,
        )
        ax.set_yscale("log")
        ax.grid(True, which="both", alpha=0.15, lw=0.5)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        ax.tick_params(labelsize=7)

    # summary bars: gross timed vs static per market
    ax = axes.flat[5]
    x = np.arange(len(ORDER))
    timed = [results[m]["sharpe_timed_gross"] for m in ORDER]
    net = [results[m]["sharpe_timed_net"] for m in ORDER]
    static = [results[m]["sharpe_static"] for m in ORDER]
    ax.bar(x - 0.27, timed, 0.27, color=COLORS["timed"], label="Timed (gross)")
    ax.bar(x, net, 0.27, color="#56B4E9", label="Timed (net of costs)")
    ax.bar(x + 0.27, static, 0.27, color=COLORS["static"], label="Static MV")
    ax.axhline(0, color="#888", lw=0.8)
    ax.set_xticks(x)
    ax.set_xticklabels([m.split(".")[0].upper() for m in ORDER], fontsize=8)
    ax.set_ylabel("Annualized OOS Sharpe", fontsize=8)
    ax.set_title("Summary — timing premium is a high-dimensional phenomenon", fontsize=9)
    ax.legend(fontsize=7, frameon=False)
    ax.grid(True, axis="y", alpha=0.15, lw=0.5)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.tick_params(labelsize=7)

    handles, labels = axes.flat[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=3, fontsize=8, frameon=False)
    fig.tight_layout(rect=(0, 0.04, 1, 0.94))
    out = _OUT / "cross_market_oos.png"
    fig.savefig(out, dpi=140, bbox_inches="tight")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
