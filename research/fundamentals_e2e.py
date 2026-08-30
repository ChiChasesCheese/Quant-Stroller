"""End-to-end production test of the fundamentals data layer.

Real EDGAR fundamentals (NetIncomeLoss, StockholdersEquity) for the committed
baseline universe → incremental store → point-in-time panels → a ROE quality
factor through run_experiment (the strategy-generator chokepoint). Proves the
whole new stack works on real data with PIT integrity.

    uv run python research/fundamentals_e2e.py
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.fundamentals.edgar import EdgarFundamentalSource
from quant.data.fundamentals.ingest import load_fundamentals
from quant.data.fundamentals.pit import as_of_panel, select_duration
from quant.data.fundamentals.quality import audit_fundamentals
from quant.data.fundamentals.store import FundamentalStore
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

CONCEPTS = ["NetIncomeLoss", "StockholdersEquity"]
MAX_TICKERS = 40  # cap EDGAR fetches for a snappy production test


def price_panel(tickers: list[str], store: CsvBarStore) -> pd.DataFrame:
    cols: dict[str, pd.Series] = {}
    for t in tickers:
        df = store.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    return pd.concat(cols, axis=1).sort_index()


def quality_signal(bundle: dict[str, pd.DataFrame], *, top_k: int = 15) -> pd.DataFrame:
    """Long the highest-ROE names (quality). roe is already PIT-aligned → causal."""
    roe = bundle["roe"]
    rank = roe.rank(axis=1, ascending=False)
    sel = (rank <= top_k).astype(float)
    return sel.div(sel.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def main() -> None:
    # qs-q3dn: 退役的 committed 根 -> vendor 缓存;名单改读单一入口(与旧目录逐字一致)。
    store = CsvBarStore(root=resolve_baseline_root())
    tickers = list(baseline_close_panel().columns)[:MAX_TICKERS]
    close = price_panel(tickers, store)
    close = close[close.index >= pd.Timestamp("2010-01-01", tz="UTC")]
    print(f"price panel: {close.shape}")

    print("loading EDGAR fundamentals (incremental: skips already-cached)...", flush=True)
    recs = load_fundamentals(
        tickers,
        CONCEPTS,
        source=EdgarFundamentalSource(),
        store=FundamentalStore(root="data/fundamentals_e2e"),
    )
    n_companies = recs["ticker"].nunique() if not recs.empty else 0
    print(f"fundamentals: {len(recs)} records across {n_companies} companies")

    # Net income is a flow reported at several durations sharing one period_end;
    # keep annual (~365d) so ROE is consistent. Equity is instant → kept by select_duration.
    annual = select_duration(recs, min_days=300, max_days=400)
    ni = as_of_panel(annual, close.index, "NetIncomeLoss")
    eq = as_of_panel(annual, close.index, "StockholdersEquity")
    common = [c for c in close.columns if c in ni.columns and c in eq.columns]
    roe = (ni[common] / eq[common]).reindex(columns=close.columns)
    print(f"ROE panel: {len(common)} companies with both concepts (annual NI / equity)")

    print("\n[data audit]")
    for g in audit_fundamentals(recs, panel=ni[common], dates=close.index):
        print(f"  {g.severity.value.upper():4} {g.name}: {g.message}")

    res = run_experiment(
        quality_signal,
        {"close": close, "roe": roe},
        family="quality_roe",
        lookback=1,
        holding=21,
        n_trials=5,
        ledger_root=LedgerRoot.canonical(),
        exp_id="e2e_quality_roe",
    )
    print(
        f"\n[verdict] {res.verdict}  OOS Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:.1%}"
    )
    for g in res.gates:
        print(f"  {g.severity.value.upper():4} {g.name}: {g.message}")


if __name__ == "__main__":
    main()
