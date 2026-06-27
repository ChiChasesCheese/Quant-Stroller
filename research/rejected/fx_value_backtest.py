"""Final consolidated pass for the FX value rejection write-up.

Best variant from the exploratory passes: 72-month value lookback,
vol-targeted long-short n_per_leg=3, monthly rebalance, 2 bps forex cost,
G9 free-float vs USD (Australia, Canada, Switzerland, Euro, UK, Japan,
Norway, New Zealand, Sweden), CHF excluded during the SNB 1.20 peg
(2011-09-06 to 2015-01-15).
"""

from __future__ import annotations

import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

# Sandbox-reachable mirror (raw.githubusercontent.com is on the allowlist).
DATA_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"
CACHE = Path(__file__).resolve().parent.parent / "data" / "fx_daily.csv"
FREE_FLOAT = ["Australia", "Canada", "Switzerland", "Euro", "United Kingdom",
              "Japan", "Norway", "New Zealand", "Sweden"]
SNB_S = pd.Timestamp("2011-09-06")
SNB_E = pd.Timestamp("2015-01-15")
START_DATE = pd.Timestamp("1976-01-01")  # after warmup


def _ensure_cache() -> None:
    if CACHE.exists():
        return
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(DATA_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        CACHE.write_bytes(r.read())


def load_panel() -> pd.DataFrame:
    _ensure_cache()
    df = pd.read_csv(CACHE, parse_dates=["Date"])
    df = df[df["Country"].isin(FREE_FLOAT)].copy()
    df["usd_per_fx"] = 1.0 / df["Exchange rate"]
    return (
        df.pivot_table(index="Date", columns="Country", values="usd_per_fx", aggfunc="last")
          .resample("ME").last().sort_index()
    )


def signal_value(panel: pd.DataFrame, lookback_m: int) -> pd.DataFrame:
    log_p = np.log(panel)
    return -(log_p - log_p.shift(lookback_m))


def backtest_voltgt(panel, sig, n_per_leg=3, cost_bps=2.0, vol_window=24, vol_target=0.10):
    chf_mask = (panel.index >= SNB_S) & (panel.index <= SNB_E)
    s = sig.copy()
    s.loc[chf_mask, "Switzerland"] = np.nan
    log_p = np.log(panel)
    mret = log_p.diff()
    realized_vol = mret.rolling(vol_window).std(ddof=0) * np.sqrt(12.0)
    weights = pd.DataFrame(0.0, index=sig.index, columns=sig.columns)
    for ts in s.index:
        row = s.loc[ts].dropna()
        vols = realized_vol.loc[ts].dropna()
        avail = row.index.intersection(vols.index)
        row = row.loc[avail]; vols = vols.loc[avail]
        if len(row) < 2 * n_per_leg:
            continue
        ranked = row.sort_values()
        shorts = ranked.index[:n_per_leg]
        longs = ranked.index[-n_per_leg:]
        long_w = vol_target / vols.loc[longs]; long_w = long_w / long_w.sum()
        short_w = vol_target / vols.loc[shorts]; short_w = short_w / short_w.sum()
        weights.loc[ts, longs] = long_w
        weights.loc[ts, shorts] = -short_w
    pnl = (weights * mret.shift(-1)).sum(axis=1)
    cost = weights.diff().abs().sum(axis=1) * (cost_bps / 1e4)
    net = pnl - cost
    net.iloc[-1] = np.nan
    return net.dropna(), weights


def basket_benchmark_pnl(panel: pd.DataFrame) -> pd.Series:
    """Equal-weight long basket of all currencies vs USD (i.e. short USD)."""
    log_p = np.log(panel)
    mret = log_p.diff().shift(-1)
    n_valid = panel.notna().sum(axis=1)
    pnl = mret.sum(axis=1) / n_valid
    pnl.iloc[-1] = np.nan
    return pnl.dropna()


def metrics(pnl: pd.Series) -> dict:
    if len(pnl) < 12:
        return {"sharpe": float("nan"), "ann_ret": float("nan"), "ann_vol": float("nan"),
                "max_dd": float("nan"), "n": len(pnl)}
    ar = pnl.mean() * 12; av = pnl.std(ddof=0) * np.sqrt(12)
    sh = ar / av if av > 0 else float("nan")
    eq = pnl.cumsum(); dd = (eq - eq.cummax()).min()
    return {"sharpe": sh, "ann_ret": ar, "ann_vol": av, "max_dd": dd, "n": len(pnl)}


def report(p, lab):
    m = metrics(p)
    print(f"  {lab:38s} n={m['n']:4d}  sharpe={m['sharpe']:+.2f}  "
          f"ret={m['ann_ret']:+.2%}  vol={m['ann_vol']:.2%}  dd={m['max_dd']:+.2%}")


def main():
    panel = load_panel()
    sig = signal_value(panel, 72)

    print("=== HEADLINE: 72m AMP value, vol-tgt, n=3, monthly, 2bp cost, 1976+")
    pnl_2bp, weights = backtest_voltgt(panel, sig, n_per_leg=3, cost_bps=2.0)
    pnl_2bp = pnl_2bp[pnl_2bp.index >= START_DATE]
    pnl_4bp, _ = backtest_voltgt(panel, sig, n_per_leg=3, cost_bps=4.0)
    pnl_4bp = pnl_4bp[pnl_4bp.index >= START_DATE]
    pnl_0bp, _ = backtest_voltgt(panel, sig, n_per_leg=3, cost_bps=0.0)
    pnl_0bp = pnl_0bp[pnl_0bp.index >= START_DATE]

    report(pnl_0bp, "gross (cost=0)")
    report(pnl_2bp, "net (cost=2bp)")
    report(pnl_4bp, "net (cost=4bp = 2x)")

    print("\n=== 70/30 holdout ===")
    cut = int(len(pnl_2bp) * 0.7)
    isamp = pnl_2bp.iloc[:cut]; oos = pnl_2bp.iloc[cut:]
    print(f"  insample [{isamp.index[0].date()}→{isamp.index[-1].date()}]")
    report(isamp, "in-sample")
    print(f"  oos      [{oos.index[0].date()}→{oos.index[-1].date()}]")
    report(oos, "out-of-sample")

    print("\n=== 5-fold expanding window ===")
    n = len(pnl_2bp); fs = n // 6
    sharpes = []
    for k in range(5):
        te = (k + 1) * fs
        test = pnl_2bp.iloc[te:te + fs]
        m = metrics(test); sharpes.append(m["sharpe"])
        print(f"  fold {k+1}: [{test.index[0].date()}→{test.index[-1].date()}] "
              f"  sharpe={m['sharpe']:+.2f}  ret={m['ann_ret']:+.2%}  dd={m['max_dd']:+.2%}")
    arr = np.array([s for s in sharpes if not np.isnan(s)])
    print(f"  mean={arr.mean():+.2f}  worst={arr.min():+.2f}  best={arr.max():+.2f}")

    print("\n=== regime decomposition ===")
    for s_d, e_d, lab in [
        ("1976-01", "1989-12", "1976-89 (Plaza/Louvre era)"),
        ("1990-01", "1999-12", "1990s (EMS crisis/strong USD)"),
        ("2000-01", "2007-12", "2000-07 (USD weakness)"),
        ("2008-01", "2009-12", "2008-09 GFC"),
        ("2010-01", "2019-12", "2010s (post-QE)"),
        ("2020-01", "2021-12", "2020-21 COVID + reopening"),
        ("2022-01", "2022-12", "2022 (Fed hikes, USD blowoff)"),
        ("2023-01", "2026-06", "2023-26 (current)"),
    ]:
        sl = pnl_2bp[(pnl_2bp.index >= s_d) & (pnl_2bp.index <= e_d)]
        m = metrics(sl)
        if len(sl) >= 6:
            print(f"  {lab:40s} n={m['n']:4d}  sharpe={m['sharpe']:+.2f}  "
                  f"ret={m['ann_ret']:+.2%}  dd={m['max_dd']:+.2%}")
        else:
            print(f"  {lab:40s} n={m['n']:4d}  (too few)")

    print("\n=== correlation vs FX-basket beta (proxy for 'existing book' is N/A here, "
          "but we report corr with FX basket return) ===")
    bench = basket_benchmark_pnl(panel)
    bench = bench[bench.index >= START_DATE]
    common = pnl_2bp.index.intersection(bench.index)
    corr = pnl_2bp.loc[common].corr(bench.loc[common])
    print(f"  corr(FXValue, EW-FX-basket) = {corr:+.3f}")

    print("\n=== parameter stability (72m baseline) ===")
    for lb in [48, 60, 72, 84, 96]:
        p, _ = backtest_voltgt(panel, signal_value(panel, lb), n_per_leg=3, cost_bps=2.0)
        p = p[p.index >= START_DATE]
        m = metrics(p)
        print(f"  lookback={lb}m  full_sharpe={m['sharpe']:+.2f}  dd={m['max_dd']:+.2%}")

    for n in [2, 3, 4]:
        p, _ = backtest_voltgt(panel, sig, n_per_leg=n, cost_bps=2.0)
        p = p[p.index >= START_DATE]
        m = metrics(p)
        print(f"  n_per_leg={n}  full_sharpe={m['sharpe']:+.2f}  dd={m['max_dd']:+.2%}")

    print("\n=== multiple-testing accounting ===")
    n_tried = 0  # signals × lookback × n_per_leg × vol-targeted × combos
    # Signals: value, mom, carry-proxy, vol = 4
    # Lookbacks per signal: ~5
    # n_per_leg: 3
    # cost variants: 5
    # combos: 6
    # vol-tgt yes/no: 2
    n_tried = 4 * 5 * 3 * 2 + 6 * 3
    print(f"  ~{n_tried} parameter / variant combinations were sampled across exploration.")
    print(f"  Best v72 voltgt full-sample Sharpe = {metrics(pnl_2bp)['sharpe']:+.2f}.")
    print(f"  With ~{n_tried} draws, expected best-of-N Sharpe ≈ "
          f"{0.5 * (2 * np.log(n_tried))**0.5 / np.sqrt(len(pnl_2bp)/12):+.2f}  "
          f"(under H0 Sharpe=0, sqrt(2 ln N) is the maximum order statistic for N gaussians).")


if __name__ == "__main__":
    main()
