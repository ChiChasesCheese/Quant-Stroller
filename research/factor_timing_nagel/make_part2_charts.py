"""Charts for the dimension dose-response study and the all-weather book.

Produces dimension_study.png (timing premium vs KJ, full vs short window, with
subset dispersion) and all_weather.png (equity curves + capital weights).

Usage:  uv run python research/factor_timing_nagel/make_part2_charts.py
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

_OUT = Path(__file__).parent
_DATA = _OUT / "data"

BLUE, ORANGE, GREEN, PINK, SKY = "#0072B2", "#D55E00", "#009E73", "#CC79A7", "#56B4E9"


def dimension_chart() -> None:
    rows = json.loads((_OUT / "dimension_study.json").read_text())["rows"]
    df = pd.DataFrame(rows)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.5, 5))
    fig.suptitle(
        "Dimension dose-response — same US market, same recipe, only K varies",
        fontsize=12,
        fontweight="bold",
    )
    for ax, win, color, label in (
        (ax1, "full_1963", BLUE, "FULL window (1963+, ~40y OOS)"),
        (ax2, "short_2004", ORANGE, "SHORT window (2004+, ~13y OOS — FX/CN-length)"),
    ):
        sub = df[df["window"] == win]
        med = sub.groupby("kj")["premium_vs_static"].median()
        ax.axhline(0, color="#888", lw=0.8)
        ax.scatter(
            sub["kj"],
            sub["premium_vs_static"],
            s=26,
            alpha=0.55,
            color=color,
            label="one factor subset",
        )
        ax.plot(med.index, med.values, "-o", color=color, lw=2, ms=5, label="median")
        ax.set_title(label, fontsize=10)
        ax.set_xlabel("KJ (managed portfolios)")
        ax.set_ylabel("Timing premium (timed - static Sharpe)")
        ax.grid(True, alpha=0.15, lw=0.5)
        ax.legend(fontsize=8, frameon=False)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(_OUT / "dimension_study.png", dpi=140, bbox_inches="tight")
    print(f"wrote {_OUT / 'dimension_study.png'}")


def all_weather_chart() -> None:
    ser = pd.read_csv(_DATA / "all_weather_series.csv", index_col=0)
    ser.index = pd.to_datetime(ser.index, utc=True)
    w = pd.read_csv(_DATA / "all_weather_weights.csv", index_col=0)
    w.index = pd.to_datetime(w.index, utc=True)
    live = ser["all_weather"].dropna().index
    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(11.5, 7.4), gridspec_kw={"height_ratios": [2.1, 1.0]}, sharex=True
    )
    fig.suptitle(
        "All-weather book — risk parity across sleeves + vol target 10% (committed data, causal)",
        fontsize=12,
        fontweight="bold",
    )
    for col, color, label in (
        ("all_weather_net", BLUE, "All-weather (net of financing)"),
        ("bench_60_40", ORANGE, "60/40 (SPX/duration)"),
        ("spx", GREEN, "SPX only"),
    ):
        eq = (1.0 + ser[col].reindex(live).fillna(0.0)).cumprod()
        ax1.plot(eq.index, eq.values, color=color, lw=1.7, label=label)
    ax1.set_yscale("log")
    ax1.set_ylabel("Growth of $1 (log)")
    ax1.grid(True, which="both", alpha=0.15, lw=0.5)
    ax1.legend(fontsize=9, frameon=False, loc="upper left")
    for s in ("top", "right"):
        ax1.spines[s].set_visible(False)

    w_live = w.reindex(live).clip(lower=0)
    colors = [BLUE, ORANGE, GREEN, PINK, SKY]
    ax2.stackplot(
        w_live.index,
        [w_live[c].to_numpy() for c in w_live.columns],
        labels=list(w_live.columns),
        colors=colors[: len(w_live.columns)],
        alpha=0.85,
    )
    ax2.set_ylabel("Capital weight")
    ax2.set_ylim(0, 1)
    ax2.legend(fontsize=7.5, frameon=False, ncol=5, loc="lower center")
    ax2.grid(True, alpha=0.12, lw=0.5)
    for s in ("top", "right"):
        ax2.spines[s].set_visible(False)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    fig.savefig(_OUT / "all_weather.png", dpi=140, bbox_inches="tight")
    print(f"wrote {_OUT / 'all_weather.png'}")


if __name__ == "__main__":
    dimension_chart()
    all_weather_chart()
