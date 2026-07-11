"""F1 暴露扩充(size + 行业哑变量)对逐日横截面 R² 的贡献 —— 合成收据 + 真实全 universe 收据.

用法::

    uv run python research/f1_size_industry_e2e.py                       # 合成数值
    uv run python research/f1_size_industry_e2e.py --real --start 2010-01-01   # 真实全 US universe
    uv run python research/f1_size_industry_e2e.py --real --limit 40           # 真实小样本冒烟
    uv run --with matplotlib python research/f1_size_industry_e2e.py --out out.png          # 合成出图
    uv run --with matplotlib python research/f1_size_industry_e2e.py --real --out real.png  # 真实出图

两个变体证同一件事:把 size + 行业哑变量加进 `style_exposures` 后,逐日横截面回归的 R²
显著抬升(市场截距已在 main 抬过一档,这两轴再补微盘 book 的主暴露)。

* **合成变体(默认)**:size/行业收益结构已知的合成 universe,种子固定、零网络——机制证明。
* **真实变体(``--real``)**:真实 S&P 500 point-in-time universe(``sp500_close_panel``,幸存者
  无偏 + PIT 遮罩),bars 走 **EODHD**(``adjusted_close`` 全复权,需 ``EODHD_API_KEY``),真实
  每股 shares outstanding + sector 来自 ``market_data/reference/us_static_shares_gics.csv``
  (由 ``scripts/seed_us_static_reference.py`` 从 Yahoo quoteSummary 落地;EODHD fundamentals
  在本档 403,故 shares/GICS 走 Yahoo)。因真实数据里部分退市名 shares/sector 缺失(NaN),
  base 与 full **每日固定在同一 valid-name 子集**上回归(见 ``_daily_r2_pair``),R² 抬升纯由
  加列贡献,不掺样本变化。

`style_exposures(size=True, shares_outstanding=)` + `sector=True, sector_map=)` 是真实调用。
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime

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


def _daily_r2_pair(
    base: dict[str, pd.DataFrame],
    full: dict[str, pd.DataFrame],
    returns: pd.DataFrame,
) -> tuple[pd.Series, pd.Series]:
    """Per-date cross-sectional R² of ``base`` and ``full`` fit on the SAME valid-name set.

    Real data has names with NaN ``size`` (no shares) or missing sector — they drop out of the
    ``full`` design matrix. Fitting ``base`` on all-finite names but ``full`` on the smaller set
    would confound "more columns" with "different sample". So each date we take the names finite
    across *both* models' columns (⊆ base's set, since full is a superset) and fit both on it —
    the R² lift is then purely the added-column effect. Minimum-norm lstsq handles the
    intercept+full-dummy rank deficiency."""
    fwd = returns.shift(-1)
    names = returns.columns
    bfac, ffac = list(base), list(full)
    r2b: dict[pd.Timestamp, float] = {}
    r2f: dict[pd.Timestamp, float] = {}
    for dt in returns.index[:-1]:
        y = fwd.loc[dt].to_numpy()
        xb = np.column_stack([np.ones(len(names)), *[base[f].loc[dt].to_numpy() for f in bfac]])
        xf = np.column_stack([np.ones(len(names)), *[full[f].loc[dt].to_numpy() for f in ffac]])
        ok = np.isfinite(y) & np.isfinite(xb).all(axis=1) & np.isfinite(xf).all(axis=1)
        if ok.sum() < len(ffac) + 2:
            continue
        yy = y[ok]
        tss = float(((yy - yy.mean()) ** 2).sum())
        if tss <= 0:
            continue
        for x, store in ((xb, r2b), (xf, r2f)):
            xx = x[ok]
            beta, *_ = np.linalg.lstsq(xx, yy, rcond=None)
            resid = yy - xx @ beta
            store[dt] = 1.0 - float((resid**2).sum()) / tss
    return pd.Series(r2b, dtype=float), pd.Series(r2f, dtype=float)


def _real_market(
    start: str, end: str, *, limit: int | None = None
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, list[str]]:
    """Real S&P 500 PIT close+volume panels (EODHD adjusted bars, survivorship-free, PIT-masked).

    Mirrors :func:`quant.data.universe.sp500_close_panel` but also captures volume (needed for the
    ``liquidity`` style so the real base matches the synthetic "5 styles + intercept"). Returns
    ``(close, volume, returns, missing)`` with columns = S&P constituent tickers."""
    from quant.core.symbols import Symbol
    from quant.data.ingest import load_bars
    from quant.data.sources.eodhd_eod_src import EODHDEODSource
    from quant.data.storage.csv_store import CsvBarStore
    from quant.data.universe import SP500Universe, _yahoo_code

    uni = SP500Universe()
    s = pd.Timestamp(start, tz="UTC")
    e = pd.Timestamp(end, tz="UTC")
    tickers = uni.tickers_in_range(s, e)
    if limit is not None:
        tickers = tickers[:limit]
    source = EODHDEODSource(adjusted=True)
    store = CsvBarStore()  # gitignored baseline cache — bars land here, never git

    closes: dict[str, pd.Series] = {}
    vols: dict[str, pd.Series] = {}
    missing: list[str] = []
    for i, ticker in enumerate(tickers, 1):
        sym = Symbol(market="us", kind="stock", code=_yahoo_code(ticker))
        df = load_bars(sym, s, e, source=source, store=store)
        if df.empty:
            missing.append(ticker)
            continue
        df = df.set_index("ts")
        closes[ticker] = df["close"]
        vols[ticker] = df["volume"]
        if i % 100 == 0:
            print(f"  … {i}/{len(tickers)} tickers loaded", file=sys.stderr)

    close = pd.concat(closes, axis=1).sort_index()
    volume = pd.concat(vols, axis=1).sort_index()
    members = uni.membership_matrix(close.index).reindex(columns=close.columns, fill_value=False)
    close = close.where(members)
    volume = volume.where(members)
    returns = close.pct_change(fill_method=None)
    return close, volume, returns, missing


def _real_reference(
    columns: pd.Index,
) -> tuple[pd.Series, dict[str, str]]:
    """Load real per-name shares outstanding + sector for ``columns`` from the seeded table."""
    from quant.config import PROJECT_ROOT

    path = PROJECT_ROOT / "market_data" / "reference" / "us_static_shares_gics.csv"
    if not path.exists():
        raise SystemExit(
            f"missing {path} — run `uv run python scripts/seed_us_static_reference.py` first"
        )
    ref = pd.read_csv(path).set_index("ticker")
    shares = ref["shares_outstanding"].reindex(columns).astype(float)
    sector_map = {
        str(t): str(ref.loc[t, "sector"])
        for t in columns
        if t in ref.index and isinstance(ref.loc[t, "sector"], str)
    }
    return shares, sector_map


def run_real(start: str, end: str, *, limit: int | None, out: str | None) -> None:
    close, volume, returns, missing = _real_market(start, end, limit=limit)
    shares, sector_map = _real_reference(close.columns)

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
    r2_base, r2_full = _daily_r2_pair(base, full, returns)

    n_sectors = len({v for v in sector_map.values()})
    print("F1 exposure expansion — REAL S&P 500 PIT universe (EODHD adjusted bars)")
    print(f"  window                 : {start} → {end}")
    print(f"  names (any-day member) : {close.shape[1]}  (missing bars: {len(missing)})")
    print(f"  names with real shares  : {int(shares.notna().sum())}")
    print(f"  sectors (real GICS)     : {n_sectors}")
    print(f"  trading days scored     : {len(r2_full)}")
    print(f"  factors base : {list(base)}")
    print(f"  factors full : {[f for f in full if f not in base]} added to base")
    print(f"  daily cross-sectional R² median  base = {r2_base.median() * 100:6.2f}%")
    print(f"  daily cross-sectional R² median  full = {r2_full.median() * 100:6.2f}%")
    print(
        f"  lift from size + industry            = "
        f"{(r2_full.median() - r2_base.median()) * 100:+6.2f} pp"
    )
    if out is not None:
        _plot(
            r2_base,
            r2_full,
            out,
            suptitle=(
                "F1 exposure expansion (size + industry) — real style_exposures() on the "
                "real S&P 500 PIT universe (EODHD adjusted bars)"
            ),
        )


def _plot(r2_base: pd.Series, r2_full: pd.Series, out: str, *, suptitle: str) -> None:
    import matplotlib.pyplot as plt

    base_c, full_c = "#3b82f6", "#dc2626"
    ink_c, muted_c = "#1f2937", "#6b7280"
    fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(11, 4.2), dpi=150)
    fig.patch.set_facecolor("white")

    ax0.hist(r2_base * 100, bins=30, color=base_c, alpha=0.55, label="base (5 styles + intercept)")
    ax0.hist(r2_full * 100, bins=30, color=full_c, alpha=0.55, label="+ size + industry")
    ax0.axvline(r2_base.median() * 100, color=base_c, lw=2, ls="--")
    ax0.axvline(r2_full.median() * 100, color=full_c, lw=2, ls="--")
    ax0.set_xlabel("daily cross-sectional R² (%)", color=ink_c)
    ax0.set_ylabel("trading days", color=ink_c)
    ax0.set_title("Size + industry lift explained variance", color=ink_c, fontsize=11)
    ax0.legend(frameon=False, fontsize=8)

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
    fig.suptitle(suptitle, color=ink_c, fontsize=11, y=1.02)
    fig.tight_layout()
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    print(f"\nsaved {out}")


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

    if out is not None:
        _plot(
            r2_base,
            r2_full,
            out,
            suptitle=(
                "F1 exposure expansion (size + industry) — real style_exposures() on a "
                "synthetic size/sector-driven universe"
            ),
        )


def _parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="F1 size+industry cross-sectional R² receipt")
    p.add_argument(
        "--real", action="store_true", help="real S&P 500 PIT universe (needs EODHD key)"
    )
    p.add_argument("--start", default="2010-01-01", help="real window start (--real)")
    p.add_argument(
        "--end",
        default=datetime.now().strftime("%Y-%m-%d"),  # display window only
        help="real window end (--real)",
    )
    p.add_argument("--limit", type=int, default=None, help="cap real universe size (smoke)")
    p.add_argument("--out", default=None, help="save the before/after chart to this PNG")
    # positional out kept for backward compat with the committed `... e2e.py out.png` invocation
    p.add_argument("out_positional", nargs="?", default=None, help=argparse.SUPPRESS)
    return p.parse_args(argv)


if __name__ == "__main__":
    args = _parse_args(sys.argv[1:])
    out_path = args.out or args.out_positional
    if args.real:
        run_real(args.start, args.end, limit=args.limit, out=out_path)
    else:
        main(out_path)
