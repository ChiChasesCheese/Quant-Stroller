"""Regime-switch (rotate to FX in bear markets) vs just holding a static blend.

Tests the intuition "detect a bear market, switch into FX value". Finding: switching DOES
beat plain equity (FX value is crisis-positive), BUT a static equity+FX blend held ALWAYS
beats the switch on Sharpe with ZERO market timing — because FX value is uncorrelated and
self-financing, diversification hands you the bear-market cushion for free, without having
to predict the bear (which is the hard, usually-unsolved part; cf. the REJECTed vol-regime
timing in this repo).

Caveats: gross of costs, FX value is full-sample (not the gated OOS), equity basket is the
committed names — qualitative ranking is the point, not the exact Sharpes.

    uv run python research/regime_switch_vs_blend_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.backtest.regime import regime_breakdown
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.data.storage.csv_store import CsvBarStore

DIRECT = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X"]
INVERT = ["USDJPY=X", "USDCAD=X", "USDCHF=X", "USDSEK=X", "USDNOK=X"]


def _fx_value_returns() -> pd.Series:
    src = YahooChartSource()
    cols = {}
    for c in DIRECT + INVERT:
        df = src.fetch_bars(
            Symbol(market="fx", kind="spot", code=c),
            datetime(2003, 1, 1, tzinfo=UTC),
            datetime(2025, 12, 31, tzinfo=UTC),
        )
        s = df.set_index("ts")["close"]
        cols[c] = (1.0 / s) if c in INVERT else s
    px = pd.DataFrame(cols).sort_index()
    lp = np.log(px)
    score = -(lp - lp.rolling(756, min_periods=252).mean())
    top = (score.rank(axis=1, ascending=False) <= 3).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= 3).astype(float)
    w = (top / 3 - bot / 3).shift(1)
    return (w * px.pct_change(fill_method=None)).sum(axis=1)


def main() -> None:
    store = CsvBarStore(root=resolve_baseline_root())
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    eq = pd.DataFrame(
        {
            t: store.read_bars(Symbol(market="us", kind="stock", code=t), "1d").set_index("ts")[
                "close"
            ]
            for t in names
            if not store.read_bars(Symbol(market="us", kind="stock", code=t), "1d").empty
        }
    ).sort_index()
    d = pd.concat(
        {"eq": eq.pct_change(fill_method=None).mean(axis=1), "fx": _fx_value_returns()}, axis=1
    ).dropna()

    eqc = (1 + d["eq"]).cumprod()
    bull = (eqc > eqc.rolling(200).mean()).shift(1).fillna(True)  # above 200d MA = "bull"
    ports = {
        "plain equity": d["eq"],
        "switch (FX in bear)": pd.Series(np.where(bull, d["eq"], d["fx"]), index=d.index),
        "static 70/30 (always)": 0.7 * d["eq"] + 0.3 * d["fx"],
        "equity + FX overlay": d["eq"] + 0.5 * d["fx"],
    }
    print(f"{'portfolio':<24}{'Sharpe':>7}{'MaxDD':>8}{'2008':>8}{'COVID':>8}")
    for nm, r in ports.items():
        m = compute_metrics((1 + r).cumprod())
        rb = regime_breakdown(r)
        print(
            f"{nm:<24}{m.sharpe:>7.2f}{m.max_drawdown:>8.1%}"
            f"{rb.loc['gfc_2008', 'total_return']:>8.1%}{rb.loc['covid_2020', 'total_return']:>8.1%}"
        )
    print("\n  Takeaway: switching beats plain equity, but the static blend beats the switch on")
    print("  Sharpe with NO market timing — diversification gives the bear cushion for free.")


if __name__ == "__main__":
    main()
