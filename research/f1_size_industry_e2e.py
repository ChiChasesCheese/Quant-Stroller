"""F1 暴露扩充(size + 行业哑变量)对逐日横截面 R² 的贡献 —— 合成收据.

用法::

    uv run python research/f1_size_industry_e2e.py                 # 数值
    uv run --with matplotlib python research/f1_size_industry_e2e.py out.png   # 出图

**数据说明(诚实边界)**:本仓库 US bars committed 基线已于 #195 退役为需 EODHD key 的远端
缓存;本沙箱既无 key、yfinance `.info`(size 表的真实来源)又被出站墙挡(SSL reset),故
**真实全 US universe 的 R² before/after 数字需带 key 的运行补上**(见 PR 说明的 follow-up)。
这里用一个 size/行业收益结构已知的**合成 universe** 证明机制:把 size + 行业哑变量加进
`style_exposures` 后,逐日横截面回归的 R² 显著抬升(市场截距已在 main 抬过一档,这两轴再补
微盘 book 的主暴露)。合成、种子固定、零网络。

`style_exposures(size=True, shares_outstanding=)` + `sector=True, sector_map=)` 是真实调用。
"""

from __future__ import annotations

import sys

import numpy as np
import pandas as pd

from quant.risk.exposures import style_exposures

N = 60  # names
T = 750  # trading days (~3y)
N_SECTORS = 6
SEED = 11


def _synthetic_market() -> tuple[pd.DataFrame, pd.Series, dict[str, str], pd.DataFrame]:
    """A universe whose daily returns are DRIVEN by (market + size + sector) factors plus
    idiosyncratic noise — so a design matrix that includes size and sector dummies explains
    materially more cross-sectional variance than the five price/vol styles alone."""
    rng = np.random.default_rng(SEED)
    names = [f"N{i:02d}" for i in range(N)]
    idx = pd.bdate_range("2020-01-01", periods=T)

    # static per-name size (log market cap ~ N) and sector label
    log_cap = rng.normal(15.0, 1.5, N)
    shares = pd.Series(np.exp(log_cap) / 100.0, index=names)  # arbitrary scale
    sector_id = rng.integers(0, N_SECTORS, N)
    sector_map = {n: f"S{sector_id[i]}" for i, n in enumerate(names)}

    # daily factor realizations
    mkt = rng.normal(0.0004, 0.010, T)
    size_fac = rng.normal(0.0, 0.006, T)  # size factor return (small-vs-big)
    sec_fac = rng.normal(0.0, 0.006, (T, N_SECTORS))  # per-sector factor return

    z_size = (log_cap - log_cap.mean()) / log_cap.std()
    ret = np.empty((T, N))
    for i in range(N):
        s = sector_id[i]
        ret[:, i] = (
            mkt  # unit market beta
            + z_size[i] * size_fac  # size loading
            + sec_fac[:, s]  # sector loading
            + rng.normal(0.0, 0.008, T)  # idiosyncratic
        )
    returns = pd.DataFrame(ret, index=idx, columns=names)
    close = 100.0 * (1.0 + returns).cumprod()
    return close, shares, sector_map, returns


def _daily_r2(exposures: dict[str, pd.DataFrame], returns: pd.DataFrame) -> pd.Series:
    """Median-friendly per-date cross-sectional OLS R² of next-day returns on the exposures
    (causal: exposures known at t explain t+1 return). Minimum-norm lstsq handles the
    intercept+full-dummy rank deficiency."""
    fwd = returns.shift(-1)
    names = returns.columns
    factors = list(exposures)
    r2 = {}
    for dt in returns.index[:-1]:
        y = fwd.loc[dt].to_numpy()
        cols = [exposures[f].loc[dt].to_numpy() for f in factors]
        x = np.column_stack([np.ones(len(names)), *cols])
        ok = np.isfinite(y) & np.isfinite(x).all(axis=1)
        if ok.sum() < len(factors) + 2:
            continue
        yy, xx = y[ok], x[ok]
        beta, *_ = np.linalg.lstsq(xx, yy, rcond=None)
        resid = yy - xx @ beta
        tss = float(((yy - yy.mean()) ** 2).sum())
        if tss <= 0:
            continue
        r2[dt] = 1.0 - float((resid**2).sum()) / tss
    return pd.Series(r2, dtype=float)


def main(out: str | None = None) -> None:
    close, shares, sector_map, returns = _synthetic_market()
    volume = pd.DataFrame(1e6, index=close.index, columns=close.columns)

    base = style_exposures(close, volume=volume, market_intercept=True)
    full = style_exposures(
        close,
        volume=volume,
        market_intercept=True,
        size=True,
        shares_outstanding=shares,
        sector=True,
        sector_map=sector_map,
    )

    r2_base = _daily_r2(base, returns)
    r2_full = _daily_r2(full, returns)
    print("F1 exposure expansion — synthetic universe (size + sector driven returns)")
    print(f"  factors base : {list(base)}")
    print(f"  factors full : {list(full)}")
    print(f"  daily cross-sectional R² median  base = {r2_base.median() * 100:6.2f}%")
    print(f"  daily cross-sectional R² median  full = {r2_full.median() * 100:6.2f}%")
    print(
        f"  lift from size + industry            = {(r2_full.median() - r2_base.median()) * 100:+6.2f} pp"
    )

    if out is None:
        return

    import matplotlib.pyplot as plt

    base_c, full_c = "#3b82f6", "#dc2626"
    ink_c, muted_c = "#1f2937", "#6b7280"
    fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(11, 4.2), dpi=150)
    fig.patch.set_facecolor("white")

    # left: R² distribution before/after
    ax0.hist(r2_base * 100, bins=30, color=base_c, alpha=0.55, label="base (5 styles + intercept)")
    ax0.hist(r2_full * 100, bins=30, color=full_c, alpha=0.55, label="+ size + industry")
    ax0.axvline(r2_base.median() * 100, color=base_c, lw=2, ls="--")
    ax0.axvline(r2_full.median() * 100, color=full_c, lw=2, ls="--")
    ax0.set_xlabel("daily cross-sectional R² (%)", color=ink_c)
    ax0.set_ylabel("trading days", color=ink_c)
    ax0.set_title("Size + industry lift explained variance", color=ink_c, fontsize=11)
    ax0.legend(frameon=False, fontsize=8)

    # right: median R² bars
    labels = ["base\n(5 styles\n+ intercept)", "+ size\n+ industry"]
    meds = [r2_base.median() * 100, r2_full.median() * 100]
    ax1.bar([0, 1], meds, width=0.55, color=[base_c, full_c], alpha=0.85)
    for i, m in enumerate(meds):
        ax1.text(i, m + 0.5, f"{m:.1f}%", ha="center", color=ink_c, fontsize=10)
    ax1.set_xticks([0, 1])
    ax1.set_xticklabels(labels, fontsize=8)
    ax1.set_ylabel("median daily R² (%)", color=ink_c)
    ax1.set_title("Median cross-sectional R²", color=ink_c, fontsize=11)

    for ax in (ax0, ax1):
        ax.spines[["top", "right"]].set_visible(False)
        ax.tick_params(colors=muted_c)
    fig.suptitle(
        "F1 exposure expansion (size + industry) — real style_exposures() on a synthetic size/sector-driven universe",
        color=ink_c,
        fontsize=11,
        y=1.02,
    )
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
