"""Five low-turnover, T+1-viable A-share factors, run end-to-end through the gated harness
on the fornax ~/dataset/cn_stock data. Web-grounded picks (low-vol / reversal / turnover /
quality / PEAD) — all documented A-share anomalies, all MONTHLY-rebalanced so they survive
the cost wall that killed the daily-reversal smoke (140%/day turnover -> -99%).

    scripts/fornax 'python research/cn_factors_e2e.py'        # from local
    ~/miniconda3/envs/zc/bin/python research/cn_factors_e2e.py # on fornax

Universe: HS300+ZZ500 point-in-time members (large/mid cap, liquid, T+1-tradeable, no
survivorship). Fundamentals aligned to price dates by `pubDate` (point-in-time, no lookahead).
Cost: A-share round-trip ~10bps (5bps sell-side stamp duty + ~2.5bps/side commission); a 2x
(20bps) robustness column is reported alongside. Long/short is the academic factor premium —
single-name A-share shorting is constrained, so the deployable form is long-top vs index.
"""

from __future__ import annotations

import glob
import os
from pathlib import Path

import numpy as np
import pandas as pd

from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

DATASET = Path(os.environ.get("CN_DATASET", str(Path.home() / "dataset" / "cn_stock")))
PRICE = DATASET / "daily" / "price"
VAL = DATASET / "daily" / "valuation"
IND = DATASET / "financials" / "indicator.parquet"
LEDGER = LedgerRoot.canonical()
FRAC = 0.2  # top/bottom quintile each leg
N_TRIALS = 5  # we test 5 distinct factors -> honest multiple-testing count for the DSR gate


# ----------------------------- data loaders -----------------------------
def _pit_membership() -> pd.DataFrame:
    """Daily HS300+ZZ500 membership mask (rebalances forward-filled) -> date x code bool."""
    frames = []
    for idx in ("hs300", "zz500"):
        c = pd.read_parquet(DATASET / "index" / f"components_{idx}.parquet")
        c["date"] = pd.to_datetime(c["date"], utc=True)
        frames.append(c)
    comp = pd.concat(frames, ignore_index=True).drop_duplicates(["date", "code"])
    wide = comp.assign(m=True).pivot_table(
        index="date", columns="code", values="m", fill_value=False
    )
    return wide.sort_index().astype(bool)


def _close_panel(codes: list[str]) -> pd.DataFrame:
    cols: dict[str, pd.Series] = {}
    for code in codes:
        fp = PRICE / f"{code}.parquet"
        if not fp.exists():
            continue
        df = pd.read_parquet(fp, columns=["date", "close", "factor", "paused", "volume"])
        df = df[df["paused"] == 0.0]
        if df.empty:
            continue
        ts = pd.to_datetime(df["date"], utc=True)
        cols[code] = pd.Series((df["close"] * df["factor"]).to_numpy(), index=ts)
    return pd.DataFrame(cols).sort_index()


def _valuation_panel(field: str, index: pd.DatetimeIndex, cols: list[str]) -> pd.DataFrame:
    """Daily panel of a valuation field (e.g. turnover_ratio), aligned to the price grid."""
    frames = []
    for fp in sorted(glob.glob(str(VAL / "*.parquet"))):
        frames.append(pd.read_parquet(fp, columns=["code", "day", field]))
    v = pd.concat(frames, ignore_index=True)
    v["day"] = pd.to_datetime(v["day"], utc=True)
    panel = v.pivot_table(index="day", columns="code", values=field, aggfunc="last").sort_index()
    panel = (
        panel.ffill()
    )  # BUGFIX: reindex(method="ffill") row-picks; carry announcements forward first
    return panel.reindex(index).reindex(columns=cols)


def _fundamental_panel(field: str, index: pd.DatetimeIndex, cols: list[str]) -> pd.DataFrame:
    """Point-in-time fundamental: value known from pubDate onward, forward-filled. No lookahead."""
    f = pd.read_parquet(IND, columns=["code", "pubDate", field])
    f["pubDate"] = pd.to_datetime(f["pubDate"], utc=True)
    f = f.dropna(subset=["pubDate"]).sort_values("pubDate")
    panel = f.pivot_table(
        index="pubDate", columns="code", values=field, aggfunc="last"
    ).sort_index()
    panel = (
        panel.ffill()
    )  # BUGFIX: reindex(method="ffill") row-picks; carry announcements forward first
    return panel.reindex(index, method="ffill").reindex(columns=cols)


# ----------------------------- portfolio construction -----------------------------
def _month_end_mask(idx: pd.DatetimeIndex) -> np.ndarray:
    s = pd.Series(np.arange(len(idx)), index=idx)
    last = s.groupby([idx.year, idx.month]).transform("max")
    return s.to_numpy() == last.to_numpy()


def monthly_ls(score: pd.DataFrame, *, frac: float = FRAC, ascending: bool = False) -> pd.DataFrame:
    """Cross-sectional long/short, REBALANCED MONTHLY (weights held flat between rebalances ->
    ~monthly turnover). ascending=False: long the HIGH score. Returns date x code weights."""
    idx = score.index
    me = _month_end_mask(idx)
    w = pd.DataFrame(np.nan, index=idx, columns=score.columns)
    for i in np.flatnonzero(me):
        s = score.iloc[i].dropna()
        if len(s) < 20:
            continue
        k = max(1, int(len(s) * frac))
        hi = s.nlargest(k).index  # high score
        lo = s.nsmallest(k).index  # low score
        row = pd.Series(0.0, index=score.columns)
        long_, short_ = (hi, lo) if not ascending else (lo, hi)
        row[long_] = 1.0 / k
        row[short_] = -1.0 / k
        w.iloc[i] = row
    return w.ffill().fillna(0.0)


# ----------------------------- the five factors -----------------------------
def main() -> None:
    member = _pit_membership()
    ever = list(member.columns)
    print(f"universe: HS300+ZZ500 PIT, {len(ever)} ever-members")
    close = _close_panel(ever)
    mask = (
        member.reindex(close.index, method="ffill")
        .reindex(columns=close.columns, fill_value=False)
        .fillna(False)
        .astype(bool)
    )
    close = close.where(mask).dropna(how="all", axis=1).dropna(how="all", axis=0)
    idx, cols = close.index, list(close.columns)
    print(f"close panel: {close.shape}  {idx.min().date()} -> {idx.max().date()}")

    turnover = _valuation_panel("turnover_ratio", idx, cols).where(mask)
    roe = _fundamental_panel("roe", idx, cols).where(mask)
    earn_yoy = _fundamental_panel("inc_net_profit_year_on_year", idx, cols).where(mask)
    print("aux panels: turnover, roe, earnings-yoy loaded\n")

    # signal_fn factories (each returns weights; monthly rebalance; causal)
    def f_lowvol(b):  # long LOW 20d vol  (ascending: long low score)
        vol = b["close"].pct_change(fill_method=None).rolling(20).std()
        return monthly_ls(vol, ascending=True)

    def f_reversal(b):  # long PAST-MONTH LOSERS (low 21d return)
        r = b["close"].pct_change(21, fill_method=None)
        return monthly_ls(r, ascending=True)

    def f_turnover(b):  # long LOW 20d-avg turnover
        t = turnover.reindex_like(b["close"]).rolling(20).mean()
        return monthly_ls(t, ascending=True)

    def f_quality(b):  # long HIGH roe (PIT)
        return monthly_ls(roe.reindex_like(b["close"]), ascending=False)

    def f_pead(b):  # long HIGH earnings-yoy surprise (PIT)
        return monthly_ls(earn_yoy.reindex_like(b["close"]), ascending=False)

    factors = [
        ("cn_lowvol", f_lowvol, 20),
        ("cn_reversal_monthly", f_reversal, 21),
        ("cn_turnover", f_turnover, 20),
        ("cn_quality_roe", f_quality, 1),
        ("cn_pead_yoy", f_pead, 1),
    ]

    print(
        f"{'factor':<22}{'fee':>5}{'OOSsharpe':>11}{'MaxDD':>9}{'CAGR':>8}{'worst-fold':>12}{'verdict':>9}"
    )
    print("-" * 80)
    results = {}
    for name, fn, lb in factors:
        for fee in (10.0, 20.0):
            res = run_experiment(
                fn,
                {"close": close},
                family=name,
                lookback=lb,
                holding=21,
                n_trials=N_TRIALS,
                fee_bps=fee,
                periods_per_year=252,
                ledger_root=LEDGER,
                exp_id=f"{name}_fee{int(fee)}",
            )
            m = res.detail["metrics"]
            folds = res.detail.get("fold_sharpes") or res.detail.get("oos_fold_sharpes") or []
            worst = min(folds) if folds else float("nan")
            print(
                f"{name:<22}{int(fee):>5}{res.sharpe:>11.2f}{100 * res.detail['max_dd']:>8.1f}%"
                f"{100 * m.get('cagr', float('nan')):>7.1f}%{worst:>12.2f}{res.verdict:>9}"
            )
            results[(name, fee)] = res
        print("-" * 80)

    # regime detail for the best base-cost factor
    best = max((k for k in results if k[1] == 10.0), key=lambda k: results[k].sharpe)
    print(f"\n=== regime detail: {best[0]} @ 10bps ===")
    from quant.backtest.report import format_report

    print(format_report(results[best]))


if __name__ == "__main__":
    main()
