"""Broader-universe fundamentals run: does the ROE quality factor survive with breadth?

The 37-name e2e got OOS Sharpe 0.79 but REJECT (deflated-sharpe not significant at
that sample size). More cross-section = more independent bets = the same Sharpe is
harder to attribute to luck. This samples a wider slice of the *point-in-time* S&P 500
constituents (including delisted names, so it's survivorship-aware), PIT-masks the
close panel by membership, builds a point-in-time ROE factor, and runs it through
run_experiment.

    N_NAMES=8 uv run python research/fundamentals_broad.py    # smoke test
    uv run python research/fundamentals_broad.py              # full run
"""

from __future__ import annotations

import os
from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.fundamentals.edgar import EdgarFundamentalSource
from quant.data.fundamentals.ingest import load_fundamentals
from quant.data.fundamentals.pit import as_of_panel, select_duration
from quant.data.fundamentals.store import FundamentalStore
from quant.data.ingest import load_bars
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

CONCEPTS = ["NetIncomeLoss", "StockholdersEquity"]
N_NAMES = int(os.environ.get("N_NAMES", "150"))
START, END = datetime(2010, 1, 1, tzinfo=UTC), datetime(2024, 12, 31, tzinfo=UTC)


def pick_universe(n: int) -> pd.DataFrame:
    c = pd.read_csv(
        "market_data/reference/sp500_constituents.csv", parse_dates=["start_date", "end_date"]
    )
    horizon = pd.Timestamp("2024-12-31")  # naive, matches parsed constituent dates
    c["tenure"] = (c["end_date"].fillna(horizon) - c["start_date"]).dt.days
    # longest-tenured names = most data; still includes names later dropped/delisted
    return c.sort_values("tenure", ascending=False).head(n).reset_index(drop=True)


def membership_mask(cons: pd.DataFrame, dates: pd.DatetimeIndex) -> pd.DataFrame:
    mask = pd.DataFrame(False, index=dates, columns=cons["ticker"].tolist())
    for _, r in cons.iterrows():
        start = pd.Timestamp(r["start_date"]).tz_localize("UTC")
        end = (
            pd.Timestamp(r["end_date"]).tz_localize("UTC") if pd.notna(r["end_date"]) else dates[-1]
        )
        mask.loc[(dates >= start) & (dates <= end), r["ticker"]] = True
    return mask


def roe_signal(bundle: dict[str, pd.DataFrame], *, top_k: int = 40) -> pd.DataFrame:
    roe = bundle["roe"]
    sel = (roe.rank(axis=1, ascending=False) <= top_k).astype(float)
    return sel.div(sel.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def main() -> None:
    cons = pick_universe(N_NAMES)
    tickers = cons["ticker"].tolist()
    print(f"universe: {len(tickers)} PIT S&P names (survivorship-aware)")

    src = YahooChartSource()
    cols: dict[str, pd.Series] = {}
    for t in tickers:
        try:
            df = load_bars(Symbol(market="us", kind="stock", code=t), START, END, source=src)
            if not df.empty:
                cols[t] = df.set_index("ts")["close"]
        except Exception:
            pass  # delisted / no Yahoo data → dropped (reported below)
    close = pd.concat(cols, axis=1).sort_index()
    close.index = pd.DatetimeIndex(close.index)
    print(f"price panel: {close.shape} ({len(cols)}/{len(tickers)} names had data)")

    mask = membership_mask(cons, close.index).reindex(columns=close.columns).fillna(False)
    close = close.where(mask)  # PIT: NaN when not an index member

    print("loading EDGAR fundamentals (incremental)...", flush=True)
    recs = load_fundamentals(
        list(cols),
        CONCEPTS,
        source=EdgarFundamentalSource(),
        store=FundamentalStore(root="data/fundamentals_broad"),
    )
    print(f"fundamentals: {len(recs)} records across {recs['ticker'].nunique()} companies")

    annual = select_duration(recs, min_days=300, max_days=400)
    ni = as_of_panel(annual, close.index, "NetIncomeLoss")
    eq = as_of_panel(annual, close.index, "StockholdersEquity")
    common = [c for c in close.columns if c in ni.columns and c in eq.columns]
    roe = (ni[common] / eq[common]).reindex(columns=close.columns).where(mask)
    print(f"ROE panel: {len(common)} companies with both concepts")

    res = run_experiment(
        roe_signal,
        {"close": close, "roe": roe},
        family="quality_roe_broad",
        lookback=1,
        holding=21,
        n_trials=10,
        ledger_root=LedgerRoot.canonical(),
        exp_id="broad_quality_roe",
    )
    print(
        f"\n[verdict] {res.verdict}  OOS Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:.1%}"
    )
    for g in res.gates:
        print(f"  {g.severity.value.upper():4} {g.name}: {g.message}")


if __name__ == "__main__":
    main()
