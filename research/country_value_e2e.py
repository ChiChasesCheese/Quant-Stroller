"""Country equity value — a candidate 2nd uncorrelated sleeve (the FX-value idea in equities).

The one lead (G10 FX value) is developed-market currency mean-reversion. The same economic
logic should apply across developed-market EQUITY indices: countries whose index is cheap
(far below its own multi-year trend) tend to revert up, expensive ones down. We rank single-
country developed ETFs (USD total-return-ish) by price vs their own 3y mean, go long the
cheap / short the rich, dollar-neutral. The two questions: does it clear the gates, and is it
uncorrelated with FX value + US equity (a genuine new sleeve, not repackaged equity beta)?

    uv run python research/country_value_e2e.py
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
from quant.portfolio.sleeves import correlation_matrix, stress_correlation

COUNTRIES = ["EWJ", "EWG", "EWU", "EWA", "EWC", "EWL", "EWQ", "EWP", "EWD", "EWN", "EWH", "EWS"]
FX_DIRECT = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X"]
FX_INVERT = ["USDJPY=X", "USDCAD=X", "USDCHF=X", "USDSEK=X", "USDNOK=X"]
START, END = datetime(2000, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)


def country_value(bundle: dict[str, pd.DataFrame], *, frac: float = 0.3) -> pd.DataFrame:
    lp = np.log(bundle["close"])
    score = -(lp - lp.rolling(756, min_periods=252).mean())  # cheap (below 3y mean) -> long
    k = max(1, int(score.shape[1] * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def _fx_value(src: YahooChartSource) -> pd.Series:
    cols = {}
    for c in FX_DIRECT + FX_INVERT:
        s = src.fetch_bars(Symbol(market="fx", kind="spot", code=c), START, END).set_index("ts")[
            "close"
        ]
        cols[c] = (1.0 / s) if c in FX_INVERT else s
    px = pd.DataFrame(cols).sort_index()
    lp = np.log(px)
    sc = -(lp - lp.rolling(756, min_periods=252).mean())
    top = (sc.rank(axis=1, ascending=False) <= 3).astype(float)
    bot = (sc.rank(axis=1, ascending=True) <= 3).astype(float)
    return ((top / 3 - bot / 3).shift(1) * px.pct_change(fill_method=None)).sum(axis=1)


def main() -> None:
    src = YahooChartSource()
    cols = {}
    for t in COUNTRIES:
        df = src.fetch_bars(Symbol(market="us", kind="stock", code=t), START, END)
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    close = pd.DataFrame(cols).sort_index()
    print(f"country universe: {close.shape} ({list(close.columns)})")

    res = run_experiment(
        country_value,
        {"close": close},
        family="country_value",
        lookback=756,
        holding=21,
        n_trials=3,
        ledger_root=LedgerRoot.canonical(),
        exp_id="country_value",
    )
    print("\n" + format_report(res))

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
    sleeves = {"equity": eq, "fx_value": _fx_value(src), "country_value": res.detail["oos_returns"]}
    print("\n[correlation with existing sleeves]")
    print(correlation_matrix(sleeves).round(2).to_string())
    st = stress_correlation(sleeves, benchmark="equity", q=0.05)
    print(
        f"  stress mean corr {st['stress_mean_corr']:+.2f} (calm {st['calm_mean_corr']:+.2f},"
        f" breakdown {st['breakdown']:+.2f})"
    )


if __name__ == "__main__":
    main()
