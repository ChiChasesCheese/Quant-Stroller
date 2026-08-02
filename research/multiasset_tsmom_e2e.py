"""Multi-asset time-series momentum (CTA / managed-futures style) via free ETFs.

The "find more uncorrelated sleeves" thread: cross-asset TSMOM (long up-trending assets,
short down-trending, vol-scaled) is the documented CTA/managed-futures factor — famous for
"crisis alpha" (uncorrelated with stocks, often positive in crashes). Unlike the REJECTed
single-asset equity TSMOM, its edge is the cross-asset BREADTH. Built on a free ETF universe
across equity / bonds / commodities / real estate, run through the gated chokepoint, then
checked as a sleeve against FX value and equity.

    uv run python research/multiasset_tsmom_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.backtest.report import format_report
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.portfolio.sleeves import correlation_matrix, diversification_report

ETFS = ["SPY", "QQQ", "EFA", "EEM", "TLT", "IEF", "LQD", "GLD", "SLV", "DBC", "USO", "VNQ"]
FX_DIRECT = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X"]
FX_INVERT = ["USDJPY=X", "USDCAD=X", "USDCHF=X", "USDSEK=X", "USDNOK=X"]
START, END = datetime(2007, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)


def tsmom(
    bundle: dict[str, pd.DataFrame], *, lookback: int = 252, vol_win: int = 63
) -> pd.DataFrame:
    c = bundle["close"]
    trend = np.sign(c.shift(1) / c.shift(lookback) - 1.0)  # 12-month trend sign, causal
    vol = c.pct_change(fill_method=None).rolling(vol_win).std()
    w = trend / vol.replace(0.0, np.nan)  # vol-scaled (equal risk per asset)
    return w.div(w.abs().sum(axis=1).replace(0.0, np.nan), axis=0).fillna(0.0)  # gross = 1


def _fx_value_returns() -> pd.Series:
    src = YahooChartSource()
    cols = {}
    for c in FX_DIRECT + FX_INVERT:
        df = src.fetch_bars(Symbol(market="fx", kind="spot", code=c), START, END)
        s = df.set_index("ts")["close"]
        cols[c] = (1.0 / s) if c in FX_INVERT else s
    px = pd.DataFrame(cols).sort_index()
    lp = np.log(px)
    score = -(lp - lp.rolling(756, min_periods=252).mean())
    top = (score.rank(axis=1, ascending=False) <= 3).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= 3).astype(float)
    return ((top / 3 - bot / 3).shift(1) * px.pct_change(fill_method=None)).sum(axis=1)


def main() -> None:
    src = YahooChartSource()
    cols = {}
    for t in ETFS:
        df = src.fetch_bars(Symbol(market="us", kind="stock", code=t), START, END)
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    close = pd.DataFrame(cols).sort_index()
    print(f"ETF universe: {close.shape} ({list(close.columns)})")

    res = run_experiment(
        tsmom,
        {"close": close},
        family="multiasset_tsmom",
        lookback=252,
        holding=21,
        n_trials=2,
        ledger_root=LedgerRoot.canonical(),
        exp_id="multiasset_tsmom",
    )
    print("\n" + format_report(res))

    # is it a NEW uncorrelated sleeve?
    store = CsvBarStore(root=resolve_baseline_root())
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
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
    sleeves = {"tsmom": res.detail["oos_returns"], "fx_value": _fx_value_returns(), "equity": eq}
    print("\n[correlation with existing sleeves]")
    print(correlation_matrix(sleeves).round(2).to_string())
    rep = diversification_report(sleeves)
    print("\n[per-sleeve Sharpe]")
    for k, v in rep["per_sleeve_sharpe"].items():  # type: ignore[union-attr]
        print(f"  {k:10} {v:+.2f}")
    print(
        f"  combined {rep['combined_sharpe']:+.2f}  | mean corr {rep['mean_correlation']:+.2f}"
        f"  | div ratio {rep['div_ratio']:.2f}"
    )


if __name__ == "__main__":
    main()
