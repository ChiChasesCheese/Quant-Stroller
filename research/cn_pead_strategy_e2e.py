"""A-share PEAD strategy — the lead, built on the real framework pipeline (CNStockSource +
MarketStructure), as the deployable market-neutral form rather than an un-shortable L/S.

Why this design (vs the earlier raw-L/S research):
  - SIGNAL: standardized unexpected earnings (SUE) — each firm's YoY net-profit surprise
    standardized by its OWN trailing history (the textbook PEAD signal), PIT-aligned by
    pubDate. Compared head-to-head with raw YoY.
  - STRUCTURE: A-share retail can't short single stocks (MarketStructure clips longs-only),
    and a pure long basket is drowned by market beta (Sharpe ~0.1). The deployable form is
    LONG the top-SUE basket + SHORT the index (IF/IC futures, which ARE shortable) to hedge
    beta -> market-neutral. We model the hedge as a synthetic equal-weight INDEX column that
    is exempt from the single-stock no-short rule.
  - FRICTIONS: MarketStructure.from_market("cn.stock") enforces no-single-stock-short +
    price-limit (limit-up/down = no fill) + T+1 on the stock_cols leg, causally, inside the gate.
  - de-lever only (vol-target that shrinks when hot, never levers a calm book up).

    scripts/fornax 'python research/cn_pead_strategy_e2e.py'

Validation: run_experiment research gate (purged-CV/DSR/data-quality/truncation) at A-share
cost, full sample AND a forward holdout (last 3y untouched). DSR reported at n_trials=1
(pre-registered confirmation of the documented PEAD anomaly) and n_trials=10 (conservative,
counting all PEAD-related configs tried this campaign).
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.core.market_structure import MarketStructure
from quant.core.symbols import Symbol
from quant.data.sources.cn_stock_src import CNStockSource
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.portfolio.construction import vol_target

DATASET = Path(os.environ.get("CN_DATASET", str(Path.home() / "dataset" / "cn_stock")))
IND = DATASET / "financials" / "indicator.parquet"
LEDGER = LedgerRoot.canonical()
START, END = datetime(2005, 1, 1, tzinfo=UTC), datetime(2026, 6, 30, tzinfo=UTC)
FRAC = 0.2


def _universe() -> list[str]:
    codes: set[str] = set()
    for idx in ("hs300", "zz500"):
        c = pd.read_parquet(DATASET / "index" / f"components_{idx}.parquet")
        codes |= set(c["code"].astype(str))
    return sorted(codes)


def _pit_mask(codes: list[str], index: pd.DatetimeIndex) -> pd.DataFrame:
    frames = []
    for idx in ("hs300", "zz500"):
        c = pd.read_parquet(DATASET / "index" / f"components_{idx}.parquet")
        c["date"] = pd.to_datetime(c["date"], utc=True)
        frames.append(c)
    comp = pd.concat(frames).drop_duplicates(["date", "code"])
    wide = (
        comp.assign(m=True)
        .pivot_table(index="date", columns="code", values="m", fill_value=False)
        .sort_index()
        .astype(bool)
    )
    return (
        wide.reindex(index, method="ffill")
        .reindex(columns=codes, fill_value=False)
        .fillna(False)
        .astype(bool)
    )


def _close_panel(codes: list[str]) -> pd.DataFrame:
    """Canonical: build the close panel through CNStockSource (the framework's cn.stock source)."""
    src = CNStockSource(root=str(DATASET))
    cols: dict[str, pd.Series] = {}
    for code in codes:
        df = src.fetch_bars(Symbol(market="cn", kind="stock", code=code), START, END)
        if not df.empty:
            cols[code] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index()


def _sue_panel(index: pd.DatetimeIndex, cols: list[str], *, standardize: bool) -> pd.DataFrame:
    """PIT earnings-surprise panel. standardize=True -> firm-level SUE (YoY surprise z-scored by
    the firm's own trailing 8-quarter history); False -> raw YoY. Forward-filled from pubDate."""
    f = pd.read_parquet(IND, columns=["code", "pubDate", "inc_net_profit_year_on_year"])
    f = f.rename(columns={"inc_net_profit_year_on_year": "yoy"}).dropna(subset=["pubDate", "yoy"])
    f["pubDate"] = pd.to_datetime(f["pubDate"], utc=True)
    f = f.sort_values(["code", "pubDate"])
    if standardize:
        g = f.groupby("code")["yoy"]
        mu = g.transform(lambda s: s.shift(1).rolling(8, min_periods=4).mean())
        sd = g.transform(lambda s: s.shift(1).rolling(8, min_periods=4).std())
        f["score"] = (f["yoy"] - mu) / sd
    else:
        f["score"] = f["yoy"]
    panel = f.pivot_table(
        index="pubDate", columns="code", values="score", aggfunc="last"
    ).sort_index()
    panel = (
        panel.ffill()
    )  # BUGFIX: reindex(method="ffill") row-picks; carry announcements forward first
    return panel.reindex(index, method="ffill").reindex(columns=cols)


def _month_end(idx: pd.DatetimeIndex) -> np.ndarray:
    s = pd.Series(np.arange(len(idx)), index=idx)
    return s.to_numpy() == s.groupby([idx.year, idx.month]).transform("max").to_numpy()


def main() -> None:
    codes = _universe()
    close = _close_panel(codes)
    mask = _pit_mask(list(close.columns), close.index)
    close = close.where(mask).dropna(how="all", axis=1).dropna(how="all", axis=0)
    idx, cols = close.index, list(close.columns)
    print(f"universe via CNStockSource: {close.shape}  {idx.min().date()} -> {idx.max().date()}")

    # synthetic equal-weight INDEX (the IF/IC hedge leg) appended as a tradeable column
    ew_ret = close.pct_change(fill_method=None).mean(axis=1).fillna(0.0)
    index_px = 100 * (1 + ew_ret).cumprod()
    close_h = close.copy()
    close_h["INDEX"] = index_px
    stock_cols = cols  # stock columns (exclude INDEX)

    ms = MarketStructure.from_market("cn.stock")
    print(
        f"market-structure cn.stock: allow_short={ms.allow_short} price_limit={ms.price_limit_pct} same_day_resell={ms.same_day_resell}"
    )

    def make_signal(score: pd.DataFrame):
        def sig(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
            sc = score.reindex_like(b["close"][stock_cols])
            me = _month_end(b["close"].index)
            w = pd.DataFrame(np.nan, index=b["close"].index, columns=b["close"].columns)
            for i in np.flatnonzero(me):
                s = sc.iloc[i].dropna()
                if len(s) < 20:
                    continue
                k = max(1, int(len(s) * FRAC))
                row = pd.Series(0.0, index=b["close"].columns)
                row[s.nlargest(k).index] = 1.0 / k  # long top-SUE basket (sum +1)
                row["INDEX"] = -1.0  # short the index = beta hedge (futures, shortable)
                w.iloc[i] = row
            return w.ffill().fillna(0.0)

        return sig

    def construct(w: pd.DataFrame, b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        w2 = w.copy()
        w2[stock_cols] = ms.enforce(
            w[stock_cols], b["close"][stock_cols]
        )  # no single-stock short + price-limit + T+1
        out = vol_target(w2, b["close"].pct_change(fill_method=None), target_vol=0.12)
        g0, g1 = w2.abs().sum(axis=1), out.abs().sum(axis=1)
        return out.mul((g0 / g1).clip(upper=1.0).fillna(1.0), axis=0).fillna(0.0)  # de-lever only

    def run(label, score, bundle, n_trials, fee, exp):
        # market="cn.stock" turns on capability-awareness; hedge_cols exempts the index-futures
        # leg (a different, shortable market) from the single-stock no-short check.
        # periods_per_year omitted on purpose: market="cn.stock" auto-annualizes by the XSHG
        # calendar (~243 trading days/yr), not a hard-coded 252.
        res = run_experiment(
            make_signal(score),
            bundle,
            family="cn_pead_strategy",
            lookback=1,
            holding=21,
            n_trials=n_trials,
            fee_bps=fee,
            construct=construct,
            ledger_root=LEDGER,
            exp_id=exp,
            market="cn.stock",
            hedge_cols=["INDEX"],
        )
        m = res.detail["metrics"]
        print(
            f"  {label:<34}{res.sharpe:>7.2f}{100 * m.get('cagr', 0):>8.1f}%{100 * res.detail['max_dd']:>8.1f}%"
            f"{m.get('sortino', 0):>8.2f}  DSR={[g.detail for g in res.gates if g.name == 'deflated_sharpe']}"
        )
        return res

    yoy = _sue_panel(idx, cols, standardize=False)
    sue = _sue_panel(idx, cols, standardize=True)
    bundle = {"close": close_h}

    print(
        "\n=== deployable market-neutral PEAD (long top-SUE basket - index hedge), cn.stock frictions ==="
    )
    print(f"  {'variant':<34}{'Sharpe':>7}{'CAGR':>8}{'MaxDD':>8}{'Sortino':>8}")
    run("raw YoY  @10bps  (n_trials=10)", yoy, bundle, 10, 10.0, "pead_yoy_full")
    run("firm SUE @10bps  (n_trials=10)", sue, bundle, 10, 10.0, "pead_sue_full")
    run("firm SUE @20bps  (2x cost)", sue, bundle, 10, 20.0, "pead_sue_2x")

    # forward holdout: last 3y untouched (params fixed above, not tuned on this window)
    cut = pd.Timestamp("2023-06-01", tz="UTC")
    bundle_fwd = {"close": close_h[close_h.index >= cut]}
    print(
        f"\n=== forward OOS holdout {cut.date()} -> {idx.max().date()} (params NOT tuned here) ==="
    )
    print(f"  {'variant':<34}{'Sharpe':>7}{'CAGR':>8}{'MaxDD':>8}{'Sortino':>8}")
    run("firm SUE @10bps  fwd  (n_trials=1)", sue, bundle_fwd, 1, 10.0, "pead_sue_fwd")

    # pre-registered confirmation: full sample, n_trials=1 (PEAD is a documented prior)
    print("\n=== pre-registered DSR (n_trials=1, full sample) ===")
    print(f"  {'variant':<34}{'Sharpe':>7}{'CAGR':>8}{'MaxDD':>8}{'Sortino':>8}")
    best = run("firm SUE @10bps  (n_trials=1)", sue, bundle, 1, 10.0, "pead_sue_prereg")

    from quant.backtest.report import format_report

    print("\n" + format_report(best))


if __name__ == "__main__":
    main()
