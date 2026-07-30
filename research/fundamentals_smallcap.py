"""ROE quality on a SMALL-CAP universe — where premia survive (less arbitraged).

Quality/value/PEAD died on US large-caps (all arbitraged). The premia are documented
to survive in small caps. EDGAR covers small-cap filers for free; small-cap prices are
free on Yahoo. company_tickers.json is sorted by size, so index ~2500-4500 is the
small-cap band — we sample it, fetch prices + fundamentals, and run a dollar-neutral
ROE quality factor.

Caveat: the universe is today's small-caps (mild survivorship/look-ahead in selection)
— an exploratory "does the signal appear at all in small caps" test, not a deployable
claim.

    N_SAMPLE=40 uv run python research/fundamentals_smallcap.py   # smoke test
    uv run python research/fundamentals_smallcap.py               # full
"""

from __future__ import annotations

import os
from datetime import UTC, datetime

import pandas as pd
import requests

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
START, END = datetime(2014, 1, 1, tzinfo=UTC), datetime(2024, 12, 31, tzinfo=UTC)
UA = "quant-research chizhang2048@gmail.com"
N_SAMPLE = int(os.environ.get("N_SAMPLE", "260"))


def smallcap_tickers(n: int) -> tuple[list[str], dict[str, str]]:
    rows = list(
        requests.get(
            "https://www.sec.gov/files/company_tickers.json", headers={"User-Agent": UA}, timeout=15
        )
        .json()
        .values()
    )
    band = rows[2500:4800]  # small-cap band of the size-sorted filer list
    step = max(1, len(band) // n)
    sample = band[::step][:n]
    cik_map = {r["ticker"].upper(): f"{int(r['cik_str']):010d}" for r in rows}
    return [r["ticker"] for r in sample], cik_map


def roe_signal(bundle: dict[str, pd.DataFrame], *, frac: float = 0.2) -> pd.DataFrame:
    roe = bundle["roe"]
    k = max(3, int(roe.notna().any().sum() * frac))  # adaptive long/short legs
    top = (roe.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (roe.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(roe.notna().any(axis=1), 0.0).fillna(0.0)


def main() -> None:
    tickers, cik_map = smallcap_tickers(N_SAMPLE)
    print(f"sampled {len(tickers)} small-cap filers", flush=True)

    src = YahooChartSource()
    cols: dict[str, pd.Series] = {}
    for t in tickers:
        try:
            df = load_bars(Symbol(market="us", kind="stock", code=t), START, END, source=src)
            if len(df) >= 1000:  # enough history to be tradable
                cols[t] = df.set_index("ts")["close"]
        except Exception:
            pass
    close = pd.concat(cols, axis=1).sort_index()
    close.index = pd.DatetimeIndex(close.index)
    print(f"price panel: {close.shape} ({len(cols)}/{len(tickers)} liquid)")

    # small-cap feeds carry corrupt ticks / un-adjusted jumps — drop names that ever
    # move >80% in a day (corrupt or biotech-binary; neither belongs in a factor test)
    bad = close.pct_change(fill_method=None).abs().max() > 0.8
    close = close.loc[:, ~bad]
    print(f"cleaned: dropped {int(bad.sum())} >80%-move names → {close.shape[1]} clean")

    print("loading EDGAR fundamentals (incremental)...", flush=True)
    recs = load_fundamentals(
        list(cols),
        CONCEPTS,
        source=EdgarFundamentalSource(cik_map=cik_map),
        store=FundamentalStore(root="data/fundamentals_smallcap"),
    )
    print(f"fundamentals: {len(recs)} records across {recs['ticker'].nunique()} companies")

    annual = select_duration(recs, min_days=300, max_days=400)
    ni = as_of_panel(annual, close.index, "NetIncomeLoss")
    eq = as_of_panel(annual, close.index, "StockholdersEquity")
    common = [c for c in close.columns if c in ni.columns and c in eq.columns]
    eqc = eq[common]
    roe = (ni[common] / eqc).where(eqc > 0).reindex(columns=close.columns)  # only positive-equity
    print(f"ROE panel: {len(common)} companies (positive-equity masked)")

    res = run_experiment(
        roe_signal,
        {"close": close, "roe": roe},
        family="quality_roe_smallcap",
        lookback=1,
        holding=21,
        n_trials=10,
        ledger_root=LedgerRoot.canonical(),
        exp_id="smallcap_quality_roe",
    )
    print(
        f"\n[verdict] {res.verdict}  OOS Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:.1%}"
    )
    for g in res.gates:
        print(f"  {g.severity.value.upper():4} {g.name}: {g.message}")


if __name__ == "__main__":
    main()
