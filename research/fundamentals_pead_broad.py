"""SUE-PEAD on a broad, diversified universe — the conceptually-correct PEAD test.

PEAD died on high-vol sectors (semis/gold/energy, Sharpe 0.30) because commodity/cycle
moves swamp the earnings-surprise drift. PEAD wants the opposite: a broad, diversified
universe where the idiosyncratic surprise signal isn't drowned. This reuses the
survivorship-aware broad S&P universe + the SUE machinery, all on cached data.

    uv run python research/fundamentals_pead_broad.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.fundamentals.edgar import EdgarFundamentalSource
from quant.data.fundamentals.ingest import load_fundamentals
from quant.data.fundamentals.pit import first_announced, select_duration
from quant.data.fundamentals.store import FundamentalStore
from quant.data.ingest import load_bars
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

# reuse the universe/mask + SUE helpers from sibling research scripts
sys.path.insert(0, str(Path(__file__).parent))
from fundamentals_broad import END, START, membership_mask, pick_universe
from fundamentals_pead import sue_panel


def pead_signal(bundle: dict[str, pd.DataFrame], *, k: int = 25) -> pd.DataFrame:
    """Dollar-neutral long top-k / short bottom-k SUE — wider books for a broad book."""
    sue = bundle["sue"]
    top = (sue.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (sue.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(sue.notna().any(axis=1), 0.0).fillna(0.0)


def main() -> None:
    cons = pick_universe(150)
    tickers = cons["ticker"].tolist()
    src = YahooChartSource()
    cols: dict[str, pd.Series] = {}
    for t in tickers:
        try:
            df = load_bars(Symbol(market="us", kind="stock", code=t), START, END, source=src)
            if not df.empty:
                cols[t] = df.set_index("ts")["close"]
        except Exception:
            pass
    close = pd.concat(cols, axis=1).sort_index()
    close.index = pd.DatetimeIndex(close.index)
    mask = membership_mask(cons, close.index).reindex(columns=close.columns).fillna(False)
    close = close.where(mask)
    print(f"price panel: {close.shape} ({len(cols)} names, PIT-masked)")

    print("loading EDGAR fundamentals (cached)...", flush=True)
    recs = load_fundamentals(
        list(cols),
        ["NetIncomeLoss"],
        source=EdgarFundamentalSource(),
        store=FundamentalStore(root="data/fundamentals_broad"),
    )
    quarterly = first_announced(select_duration(recs, min_days=80, max_days=100))
    print(f"quarterly NI events: {len(quarterly)} across {quarterly['ticker'].nunique()} stocks")

    sue = sue_panel(quarterly, close.index).reindex(columns=close.columns).where(mask)
    res = run_experiment(
        pead_signal,
        {"close": close, "sue": sue},
        family="sue_pead_broad",
        lookback=1,
        holding=63,
        n_trials=5,
        ledger_root=LedgerRoot.canonical(),
        exp_id="pead_broad",
    )
    print(
        f"\n[verdict] {res.verdict}  OOS Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:.1%}"
    )
    for g in res.gates:
        print(f"  {g.severity.value.upper():4} {g.name}: {g.message}")


if __name__ == "__main__":
    main()
