"""Stress vs calm correlation of our real sleeves — does our diversification break down?

Average correlation lies: it's the crisis correlation that decides whether a portfolio of
"uncorrelated" sleeves actually protects you when it matters. This runs the framework's
stress_correlation on the real sleeves (FX value, multi-asset TSMOM) against an equity
benchmark, splitting on equity's worst 5% days. A POSITIVE breakdown = diversification
degrades under stress (the 2008 multi-strat failure mode); ~0 or negative = the sleeves hold.

    uv run python research/stress_correlation_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.data.storage.csv_store import CsvBarStore
from quant.portfolio.sleeves import stress_correlation

DIRECT = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X"]
INVERT = ["USDJPY=X", "USDCAD=X", "USDCHF=X", "USDSEK=X", "USDNOK=X"]
ETFS = ["SPY", "QQQ", "EFA", "EEM", "TLT", "IEF", "LQD", "GLD", "SLV", "DBC", "USO", "VNQ"]
START, END = datetime(2007, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)


def _fx_value_returns(src: YahooChartSource) -> pd.Series:
    cols = {}
    for c in DIRECT + INVERT:
        s = src.fetch_bars(Symbol(market="fx", kind="spot", code=c), START, END).set_index("ts")[
            "close"
        ]
        cols[c] = (1.0 / s) if c in INVERT else s
    px = pd.DataFrame(cols).sort_index()
    lp = np.log(px)
    score = -(lp - lp.rolling(756, min_periods=252).mean())
    top = (score.rank(axis=1, ascending=False) <= 3).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= 3).astype(float)
    return ((top / 3 - bot / 3).shift(1) * px.pct_change(fill_method=None)).sum(axis=1)


def _tsmom_returns(src: YahooChartSource) -> pd.Series:
    cols = {}
    for t in ETFS:
        df = src.fetch_bars(Symbol(market="us", kind="stock", code=t), START, END)
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    c = pd.DataFrame(cols).sort_index()
    trend = np.sign(c.shift(1) / c.shift(252) - 1.0)
    vol = c.pct_change(fill_method=None).rolling(63).std()
    w = trend / vol.replace(0.0, np.nan)
    w = w.div(w.abs().sum(axis=1).replace(0.0, np.nan), axis=0)
    return (w.shift(1) * c.pct_change(fill_method=None)).sum(axis=1)


def main() -> None:
    src = YahooChartSource()
    store = CsvBarStore(root="market_data")
    names = sorted(p.name for p in Path("market_data/us/stock").iterdir() if p.is_dir())
    eq = (
        pd.DataFrame(
            {
                t: store.read_bars(Symbol(market="us", kind="stock", code=t), "1d").set_index("ts")[
                    "close"
                ]
                for t in names
                if not store.read_bars(Symbol(market="us", kind="stock", code=t), "1d").empty
            }
        )
        .pct_change(fill_method=None)
        .mean(axis=1)
    )

    sleeves = {"equity": eq, "fx_value": _fx_value_returns(src), "tsmom": _tsmom_returns(src)}
    rep = stress_correlation(sleeves, benchmark="equity", q=0.05)
    print("[calm days — correlation]")
    print(rep["calm_corr"].round(2).to_string())  # type: ignore[union-attr]
    print("\n[stress days — worst 5% equity — correlation]")
    print(rep["stress_corr"].round(2).to_string())  # type: ignore[union-attr]
    print(f"\n  calm mean corr   : {rep['calm_mean_corr']:+.2f}")
    print(f"  stress mean corr : {rep['stress_mean_corr']:+.2f}")
    print(
        f"  breakdown        : {rep['breakdown']:+.2f}  (>0 = diversification degrades in stress)"
    )
    verdict = "HOLDS (no breakdown)" if rep["breakdown"] <= 0.1 else "BREAKS DOWN"  # type: ignore[operator]
    print(f"\n  verdict: our sleeves' diversification {verdict} under equity stress.")


if __name__ == "__main__":
    main()
