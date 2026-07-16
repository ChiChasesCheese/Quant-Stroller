"""Render the reproduction's OOS equity curves + Sharpe bars to a PNG.

Categorical identity uses the Okabe-Ito colorblind-safe palette; one y-axis per
panel, thin marks, series direct-labeled (no legend-only encoding).

Usage:  uv run python research/factor_timing_nagel/make_chart.py
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from quant.data.factors.catalog import FF5_TIMING_FACTORS
from quant.data.factors.ingest import factor_panel
from quant.factortiming.managed import build_managed
from quant.factortiming.timing import TimingConfig, run_factor_timing

sys.path.insert(0, str(Path(__file__).parent))
from reproduce import _high_dim_predictors

# Okabe-Ito (colorblind-safe): identity assigned in fixed order, never cycled.
COLORS = {
    "Timed (3-layer shrinkage)": "#0072B2",
    "Static mean-variance": "#D55E00",
    "Equal weight": "#009E73",
    "Naive (λ=0, no weight shrinkage)": "#CC79A7",
}
_OUT = Path(__file__).parent / "oos_equity.png"


def main() -> None:
    factors = factor_panel(
        list(FF5_TIMING_FACTORS),
        datetime(1963, 7, 1, tzinfo=UTC),
        datetime(2022, 12, 31, tzinfo=UTC),
    ).dropna(how="any")
    m = build_managed(factors, _high_dim_predictors(factors))
    res = run_factor_timing(m, TimingConfig(min_train=120, oos_months=12))
    series = {
        "Timed (3-layer shrinkage)": res.oos_returns,
        "Static mean-variance": res.static_returns,
        "Equal weight": res.equal_weight_returns,
        "Naive (λ=0, no weight shrinkage)": res.naive_returns,
    }
    ppy = res.config.periods_per_year

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(13, 5.6), gridspec_kw={"width_ratios": [2.4, 1.0]}
    )
    fig.suptitle(
        "Optimal Factor Timing in a High-Dimensional Setting — offline reproduction\n"
        f"FF factors x {len(m.columns)} managed portfolios, expanding-window OOS "
        f"{res.oos_returns.index.min().year}-{res.oos_returns.index.max().year}",
        fontsize=12,
        fontweight="bold",
    )

    # Panel 1: cumulative growth of $1 (log scale — multiplicative comparison).
    # The three benchmark curves converge at the right edge; stagger their end-labels
    # so identity stays legible (Timed sits well above, no offset needed).
    label_dy = {
        "Timed (3-layer shrinkage)": 4,
        "Static mean-variance": 9,
        "Equal weight": -2,
        "Naive (λ=0, no weight shrinkage)": -13,
    }
    for name, r in series.items():
        eq = (1.0 + r.fillna(0.0)).cumprod()
        ax1.plot(eq.index, eq.values, color=COLORS[name], lw=1.6, label=name)
        ax1.annotate(
            name,
            xy=(eq.index[-1], eq.values[-1]),
            xytext=(6, label_dy[name]),
            textcoords="offset points",
            color=COLORS[name],
            fontsize=8,
            va="center",
            fontweight="medium",
        )
    ax1.set_yscale("log")
    ax1.set_ylabel("Growth of $1 (log)")
    ax1.grid(True, which="both", alpha=0.18, lw=0.6)
    for s in ("top", "right"):
        ax1.spines[s].set_visible(False)

    # Panel 2: annualized OOS Sharpe (the headline magnitudes)
    sharpes = {n: float(r.mean() / r.std() * np.sqrt(ppy)) for n, r in series.items()}
    names = list(sharpes)
    ax2.barh(
        range(len(names)),
        [sharpes[n] for n in names],
        color=[COLORS[n] for n in names],
        height=0.62,
    )
    for i, n in enumerate(names):
        ax2.text(
            sharpes[n] + 0.01,
            i,
            f"{sharpes[n]:.2f}",
            va="center",
            fontsize=9,
            fontweight="bold",
            color="#222",
        )
    ax2.set_yticks(range(len(names)))
    ax2.set_yticklabels([n.split(" (")[0] for n in names], fontsize=8)
    ax2.invert_yaxis()
    ax2.set_xlabel("Annualized OOS Sharpe")
    ax2.set_xlim(0, max(sharpes.values()) * 1.22)
    ax2.grid(True, axis="x", alpha=0.18, lw=0.6)
    for s in ("top", "right", "left"):
        ax2.spines[s].set_visible(False)

    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(_OUT, dpi=140, bbox_inches="tight")
    print(
        f"wrote {_OUT}  |  Sharpe: "
        + ", ".join(f"{n.split(' (')[0]}={v:.2f}" for n, v in sharpes.items())
    )


if __name__ == "__main__":
    main()
