"""Rebalance timing luck (Hoffstein) 定量 + tranche 削减 —— 行为收据.

用法::

    uv run python research/timing_luck_e2e.py                 # 数值
    uv run --with matplotlib python research/timing_luck_e2e.py out.png   # 出图

在一个**合成 12-1 动量 sleeve** 上量化"再平衡日运气":同一月频信号,只因在月内不同
交易日再平衡,年化 Sharpe 差多少(bandwidth = max-min over offsets);再用 K 个错开
tranche 取均值,看时点方差被削掉多少。合成数据(种子固定)、零网络——committed bars
基线已于 #195 退役,而工具本就与具体信号解耦,合成场景足以证明性质。

注:>0.2 Sharpe bandwidth 即建议把该月频 family tranche 化进 book 工程(mini-design 验收)。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # make `research.portfolio_lab` importable when run as a script

from research.portfolio_lab.timing_luck import (  # noqa: E402
    book_sharpe,
    rebalance_on_offset,
    timing_luck_bandwidth,
    tranche_weights,
)

N_ASSETS = 12
TOP_K = 3
SEED = 11


def _synthetic_sleeve() -> tuple[pd.DataFrame, pd.DataFrame]:
    """A daily 12-1 momentum top-K target-weight panel over a synthetic universe whose
    leadership rotates month to month (so the intra-month rebalance day genuinely
    matters). Returns (daily_target, returns)."""
    idx = pd.bdate_range("2010-01-01", "2025-12-31")
    rng = np.random.default_rng(SEED)
    cols = [f"A{i:02d}" for i in range(N_ASSETS)]
    # each asset gets a slowly-drifting expected return (regime rotation) + noise.
    months = idx.to_period("M")
    uniq = months.unique()
    drift = pd.DataFrame(index=idx, columns=cols, dtype=float)
    base = rng.normal(0.0, 0.0006, size=(len(uniq), N_ASSETS))
    for m_i, m in enumerate(uniq):
        drift.loc[months == m, :] = base[m_i]
    noise = rng.normal(0.0, 0.012, size=(len(idx), N_ASSETS))
    returns = pd.DataFrame(drift.to_numpy() + noise, index=idx, columns=cols)

    # 12-1 momentum: trailing 252d cumulative return, skip last 21d, ranked daily.
    logret = np.log1p(returns)
    mom = logret.shift(21).rolling(231).sum()  # 252-21 window ending 21d ago
    rank = mom.rank(axis=1, ascending=False)
    target = (rank <= TOP_K).astype(float)
    target = target.div(target.sum(axis=1), axis=0).fillna(0.0)  # equal-weight top-K
    return target, returns


def main(out: str | None = None) -> None:
    target, returns = _synthetic_sleeve()
    offsets = range(0, 21)
    res = timing_luck_bandwidth(target, returns, offsets=offsets)

    print("Rebalance timing luck — synthetic 12-1 momentum top-3 sleeve (2010-2025)")
    print("  per-offset annualized Sharpe (offset = intra-month trading day):")
    for o in offsets:
        print(f"    offset {o:>2}: {res.sharpe_by_offset.loc[o]:+.3f}")
    print(f"  bandwidth (max-min) = {res.bandwidth:.3f} Sharpe   std = {res.std:.3f}")
    verdict = "TRANCHE (bandwidth > 0.2)" if res.bandwidth > 0.2 else "single-point OK (<0.2)"
    print(f"  verdict: {verdict}")

    # single-point (offset 0) vs evenly-staggered K-tranche books
    single = book_sharpe(rebalance_on_offset(target, 0), returns)
    ks = [1, 3, 7, 21]
    tranche_sharpe = {}
    for k in ks:
        step = 21 // k
        offs = [j * step for j in range(k)]
        tranche_sharpe[k] = book_sharpe(tranche_weights(target, offsets=offs), returns)
    print(f"\n  single-point (offset 0) Sharpe = {single:+.3f}")
    for k in ks:
        print(f"  K={k:>2} evenly-staggered tranche Sharpe = {tranche_sharpe[k]:+.3f}")

    if out is None:
        return

    import matplotlib.pyplot as plt

    eff_c, prop_c = "#dc2626", "#3b82f6"
    ink_c, muted_c, grid_c = "#1f2937", "#6b7280", "#e5e7eb"

    fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(11, 4.2), dpi=150)
    fig.patch.set_facecolor("white")

    # left: Sharpe vs intra-month rebalance offset (the timing-luck band)
    xs = list(offsets)
    ys = [res.sharpe_by_offset.loc[o] for o in xs]
    ax0.plot(xs, ys, "-o", color=prop_c, lw=2, ms=5, zorder=3)
    ax0.axhspan(min(ys), max(ys), color=grid_c, alpha=0.5, zorder=1)
    ax0.text(
        len(xs) * 0.5,
        (min(ys) + max(ys)) / 2,
        f"bandwidth\n{res.bandwidth:.2f} Sharpe",
        ha="center",
        color=muted_c,
        fontsize=9,
    )
    ax0.set_xlabel("intra-month rebalance day (offset)", color=ink_c)
    ax0.set_ylabel("annualized Sharpe", color=ink_c)
    ax0.set_title("Same signal, different rebalance day = luck", color=ink_c, fontsize=11)

    # right: tranche count vs Sharpe dispersion collapse (single point spread vs K-tranche)
    ax1.axhspan(min(ys), max(ys), color=grid_c, alpha=0.5, zorder=1, label="single-point spread")
    ax1.plot(
        ks,
        [tranche_sharpe[k] for k in ks],
        "-o",
        color=eff_c,
        lw=2,
        ms=6,
        zorder=3,
        label="K-tranche Sharpe",
    )
    ax1.set_xscale("log", base=2)
    ax1.set_xticks(ks)
    ax1.set_xticklabels([str(k) for k in ks])
    ax1.set_xlabel("number of staggered tranches K", color=ink_c)
    ax1.set_ylabel("annualized Sharpe", color=ink_c)
    ax1.set_title("Averaging K tranches collapses timing luck", color=ink_c, fontsize=11)
    ax1.legend(frameon=False, fontsize=9)

    for ax in (ax0, ax1):
        ax.spines[["top", "right"]].set_visible(False)
        ax.tick_params(colors=muted_c)
    fig.suptitle(
        "Rebalance timing luck — real timing_luck_bandwidth() / tranche_weights() on a synthetic momentum sleeve",
        color=ink_c,
        fontsize=11.5,
        y=1.02,
    )
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
