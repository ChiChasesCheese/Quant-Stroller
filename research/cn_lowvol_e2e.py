"""A-share long-only low-volatility enhancement — built with STRICT, verified data handling.

Data correctness is the whole point of this script:
  1. RETURNS use ``close/pre_close - 1`` (jqdata's corporate-action-adjusted prev close), NOT
     ``close.pct_change()``. The data's ``factor`` is 1.0 (raw, unadjusted prices) and ex-div /
     split days have ``pre_close != prior close`` — 841 such events / 335k days here, max single
     gap 75%. Naive close-to-close returns book a spurious -X% on every distribution, which
     especially pollutes a VOLATILITY factor. We rebuild a clean back-adjusted total-return index.
  2. ``paused`` (suspended) days dropped.
  3. Survivorship-free PIT HS300+ZZ500 universe (members as of each date; dropped names included).
  4. A-share frictions via ``MarketStructure.from_market("cn.stock")``: no single-stock short
     (long-only here, so the trade_mode gate passes), ±10% price-limit (limit days don't fill), T+1.
  5. Annualization from the XSHG trading calendar (≈242/yr) via ``market="cn.stock"``, not 252.
  6. A-share round-trip cost from cn_stock.yaml (commission 2.5 + sell-side stamp 5 + slippage).

Strategy: hold the lowest-60d-vol quintile (the most robust, long-side-effective A-share anomaly),
equal weight, monthly rebalance (low turnover). Long-only because retail can't short single
A-shares. Benchmarked vs buy-and-hold equal-weight index. We also run the SAME strategy on naive
(unadjusted) returns to show the data handling materially changes the result.

    scripts/fornax 'python research/cn_lowvol_e2e.py'
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.market_structure import MarketStructure
from quant.experiment.harness import run_experiment

DATASET = Path(os.environ.get("CN_DATASET", str(Path.home() / "dataset" / "cn_stock")))
PRICE = DATASET / "daily" / "price"
LEDGER = Path("research/ledger")
FEE_BPS = 10.0  # A-share one-way-ish per-turnover: ~commission 2.5 + slippage 5 + amortized stamp
VOL_LB, FRAC = 60, 0.2


def _universe() -> list[str]:
    codes: set[str] = set()
    for idx in ("hs300", "zz500"):
        codes |= set(pd.read_parquet(DATASET / "index" / f"components_{idx}.parquet")["code"].astype(str))
    return sorted(codes)


def _pit_mask(codes: list[str], index: pd.DatetimeIndex) -> pd.DataFrame:
    frames = []
    for idx in ("hs300", "zz500"):
        c = pd.read_parquet(DATASET / "index" / f"components_{idx}.parquet")
        c["date"] = pd.to_datetime(c["date"], utc=True)
        frames.append(c)
    comp = pd.concat(frames).drop_duplicates(["date", "code"])
    wide = comp.assign(m=True).pivot_table(index="date", columns="code", values="m", fill_value=False).sort_index().astype(bool)
    return wide.reindex(index, method="ffill").reindex(columns=codes, fill_value=False).fillna(False).astype(bool)


def _price_panels(codes: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (adjusted_close, naive_close) panels. adjusted = back-cumulated close/pre_close
    total return (corporate-action correct); naive = raw close (the wrong, ex-div-polluted one)."""
    adj_cols: dict[str, pd.Series] = {}
    naive_cols: dict[str, pd.Series] = {}
    for code in codes:
        fp = sorted(PRICE.glob(f"{code}.*.parquet")) or [PRICE / f"{code}.parquet"]
        fp = next((p for p in fp if p.exists()), None)
        if fp is None:
            continue
        df = pd.read_parquet(fp, columns=["date", "close", "pre_close", "paused"])
        df = df[df["paused"] == 0.0].sort_values("date")
        if len(df) < VOL_LB + 5:
            continue
        ts = pd.to_datetime(df["date"], utc=True)
        ret = (df["close"] / df["pre_close"] - 1.0).to_numpy()
        ret[0] = 0.0  # first bar has no valid prior
        ret = np.where(np.isfinite(ret), ret, 0.0)
        adj = float(df["close"].iloc[0]) * np.cumprod(1.0 + ret)  # clean total-return index
        adj_cols[code] = pd.Series(adj, index=ts)
        naive_cols[code] = pd.Series(df["close"].to_numpy(), index=ts)
    return pd.DataFrame(adj_cols).sort_index(), pd.DataFrame(naive_cols).sort_index()


def low_vol_long(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Long-only: hold the lowest-trailing-vol quintile, equal weight, rebalanced monthly."""
    close = bundle["close"]
    vol = close.pct_change(fill_method=None).rolling(VOL_LB).std()
    idx = close.index
    # Rebalance on the FIRST trading day of each month — detected from the *prior* bar's month
    # (month change), so it's strictly causal and, unlike a "last day of month" max, does not
    # shift when future bars are truncated (which is what the truncation-invariance gate checks).
    per = pd.PeriodIndex(idx, freq="M")
    is_reb = np.empty(len(idx), dtype=bool)
    is_reb[0] = True
    is_reb[1:] = per[1:] != per[:-1]
    w = pd.DataFrame(np.nan, index=idx, columns=close.columns)
    for i in np.flatnonzero(is_reb):
        v = vol.iloc[i].dropna()
        if len(v) < 20:
            continue
        k = max(1, int(len(v) * FRAC))
        row = pd.Series(0.0, index=close.columns)
        row[v.nsmallest(k).index] = 1.0 / k  # equal-weight the calmest names (100% long)
        w.iloc[i] = row
    return w.ffill().fillna(0.0)


def _bh(close: pd.DataFrame, ppy: int) -> object:
    return compute_metrics((1 + close.pct_change(fill_method=None).mean(axis=1)).cumprod(), periods_per_year=ppy)


def main() -> None:
    codes = _universe()
    adj, naive = _price_panels(codes)
    mask = _pit_mask(list(adj.columns), adj.index)
    adj = adj.where(mask).dropna(how="all", axis=1).dropna(how="all", axis=0)
    naive = naive.reindex_like(adj).where(mask.reindex_like(adj))
    print(f"PIT universe: {adj.shape}  {adj.index.min().date()} -> {adj.index.max().date()}")

    ms_construct = MarketStructure.from_market("cn.stock").as_construct()
    common = dict(family="cn_lowvol", lookback=VOL_LB, holding=21, n_trials=2,
                  ledger_root=LEDGER, market="cn.stock", construct=ms_construct)

    # buy-and-hold benchmark (correctly adjusted), annualized by the XSHG calendar (242)
    from quant.core.clock import daily_periods_per_year
    ppy = daily_periods_per_year("XSHG")
    bh = _bh(adj, ppy)
    print(f"\n{'strategy':<40}{'Sharpe':>8}{'CAGR':>8}{'MaxDD':>8}")
    print("-" * 64)
    print(f"{'Buy&Hold equal-weight index (adj)':<40}{bh.sharpe:>8.2f}{100 * bh.summary().get('cagr', 0):>7.1f}%{100 * bh.max_drawdown:>7.1f}%")

    # the strategy on CORRECTLY-adjusted returns
    res = run_experiment(low_vol_long, {"close": adj}, fee_bps=FEE_BPS, exp_id="cn_lowvol_adj", **common)  # type: ignore[arg-type]
    m = res.detail["metrics"]
    print(f"{'Low-vol long-only (ADJ close/pre_close)':<40}{res.sharpe:>8.2f}{100 * m.get('cagr', 0):>7.1f}%{100 * res.detail['max_dd']:>7.1f}%  verdict={res.verdict}")

    # the SAME strategy on NAIVE (unadjusted) returns — to show data handling changes the answer
    res_n = run_experiment(low_vol_long, {"close": naive}, fee_bps=FEE_BPS, exp_id="cn_lowvol_naive", **common)  # type: ignore[arg-type]
    mn = res_n.detail["metrics"]
    print(f"{'Low-vol long-only (NAIVE raw close)':<40}{res_n.sharpe:>8.2f}{100 * mn.get('cagr', 0):>7.1f}%{100 * res_n.detail['max_dd']:>7.1f}%  <- ex-div-polluted")

    print(f"\nannualization used (market=cn.stock): {ppy}/yr")
    print("trade_mode gate:", next((g.message for g in res.gates if g.name == "trade_mode"), "n/a"))
    from quant.backtest.report import format_report
    print("\n" + format_report(res))


if __name__ == "__main__":
    main()
