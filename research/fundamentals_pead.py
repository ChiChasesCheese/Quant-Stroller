"""SUE-PEAD on high-volatility sectors: semiconductors, gold miners, energy.

PEAD is an event-driven anomaly: after a positive earnings *surprise* a stock tends
to keep drifting up for ~1-3 months (and vice versa) — investors under-react to the
new information. It's one of the most robust, hardest-to-arbitrage effects and, unlike
static value/quality sorts, it often survives in large-caps.

NOTE: PEAD needs *earnings*, so it applies to the STOCKS in these sectors, not the
commodities. Gold the metal / crude oil have no earnings — we proxy them with gold
miners and energy companies.

Surprise = standardized unexpected earnings (SUE): this quarter's net income minus the
same quarter a year ago, divided by the stock's own history of those changes. Uses the
FIRST-announced figure (first_announced) aligned to its filing date, so it's strictly
point-in-time. Signal: dollar-neutral long top-SUE / short bottom-SUE, held ~63 days.

    SECTORS=semis uv run python research/fundamentals_pead.py   # smoke test
    uv run python research/fundamentals_pead.py                 # all three sectors
"""

from __future__ import annotations

import os
from datetime import UTC, datetime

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

SECTORS = {
    "semis": [
        "NVDA",
        "AMD",
        "AVGO",
        "INTC",
        "QCOM",
        "TXN",
        "MU",
        "AMAT",
        "LRCX",
        "KLAC",
        "ADI",
        "MRVL",
        "NXPI",
        "MCHP",
        "ON",
        "SWKS",
        "QRVO",
    ],
    "gold": ["NEM", "GOLD", "AEM", "FNV", "WPM", "KGC", "AU", "RGLD"],
    "energy": [
        "XOM",
        "CVX",
        "COP",
        "OXY",
        "SLB",
        "EOG",
        "PSX",
        "MPC",
        "VLO",
        "HAL",
        "DVN",
        "FANG",
        "HES",
        "BKR",
        "WMB",
        "KMI",
        "APA",
    ],
}
START, END = datetime(2012, 1, 1, tzinfo=UTC), datetime(2026, 6, 27, tzinfo=UTC)


def sue_panel(events: pd.DataFrame, dates: pd.DatetimeIndex) -> pd.DataFrame:
    """Standardized unexpected earnings as-of each date (filed-date anchored, ffilled)."""
    cols: dict[str, pd.Series] = {}
    for ticker, g in events.groupby("ticker"):
        g = g.sort_values("period_end").reset_index(drop=True)
        prior = g[["period_end", "value"]].rename(columns={"period_end": "pe", "value": "v_prior"})
        prior["key"] = prior["pe"] + pd.Timedelta(days=365)
        m = pd.merge_asof(
            g,
            prior.sort_values("key")[["key", "v_prior"]],
            left_on="period_end",
            right_on="key",
            direction="nearest",
            tolerance=pd.Timedelta(days=50),
        )
        surprise = m["value"] - m["v_prior"]
        sue = surprise / surprise.rolling(8, min_periods=4).std()
        s = pd.Series(sue.to_numpy(), index=pd.DatetimeIndex(m["filed_date"]))
        s = s[~s.index.duplicated(keep="last")]
        cols[str(ticker)] = s.reindex(s.index.union(dates)).sort_index().ffill().reindex(dates)
    return pd.DataFrame(cols, index=dates)


def pead_signal(bundle: dict[str, pd.DataFrame], *, k: int = 8) -> pd.DataFrame:
    """Dollar-neutral: long the k highest-SUE names, short the k lowest."""
    sue = bundle["sue"]
    top = (sue.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (sue.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(sue.notna().any(axis=1), 0.0).fillna(0.0)


def main() -> None:
    which = os.environ.get("SECTORS")
    tickers = SECTORS[which] if which else sorted({t for v in SECTORS.values() for t in v})
    print(f"universe: {len(tickers)} stocks ({which or 'semis+gold+energy'})")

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
    print(f"price panel: {close.shape} ({len(cols)}/{len(tickers)} had data)")

    print("loading EDGAR fundamentals (incremental)...", flush=True)
    recs = load_fundamentals(
        list(cols),
        ["NetIncomeLoss"],
        source=EdgarFundamentalSource(),
        store=FundamentalStore(root="data/fundamentals_pead"),
    )
    # quarterly net income (~90-day duration), first print only → the surprise
    quarterly = first_announced(select_duration(recs, min_days=80, max_days=100))
    print(f"quarterly NI events: {len(quarterly)} across {quarterly['ticker'].nunique()} stocks")

    sue = sue_panel(quarterly, close.index).reindex(columns=close.columns)
    res = run_experiment(
        pead_signal,
        {"close": close, "sue": sue},
        family="sue_pead",
        lookback=1,
        holding=63,
        n_trials=5,
        ledger_root=LedgerRoot.canonical(),
        exp_id=f"pead_{which or 'all'}",
    )
    print(
        f"\n[verdict] {res.verdict}  OOS Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:.1%}"
    )
    for g in res.gates:
        print(f"  {g.severity.value.upper():4} {g.name}: {g.message}")


if __name__ == "__main__":
    main()
