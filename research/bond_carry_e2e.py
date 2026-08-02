"""Bond term-premium timing — a candidate SECOND uncorrelated sleeve (fixed income).

The yield-curve slope predicts bond excess returns (Fama-Bliss / Cochrane-Piazzesi): a steep
curve = high term premium on offer, so go long duration; flat/inverted = stand down. Signal:
the 10y-3m term spread (FRED T10Y3M, free), z-scored vs a trailing 3y window, lagged 1 day
for causality. Position: scaled long-duration (TLT) when steep.

The two honest questions: (1) does the TIMING add alpha over just buy-holding TLT, or is it
just bond beta? (2) is the resulting stream an uncorrelated/crisis-positive SLEEVE vs FX value
and equity? Caveat: TLT price return (coupons omitted) — understates total return but the
slope->return predictability shows in price; a clean first look, not the final word.

    uv run python research/bond_carry_e2e.py
"""

from __future__ import annotations

import io
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import requests

from quant.backtest.metrics import compute_metrics
from quant.backtest.regime import regime_breakdown
from quant.backtest.report import format_report
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.portfolio.sleeves import correlation_matrix, stress_correlation

START, END = datetime(2003, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)
DIRECT = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X"]
INVERT = ["USDJPY=X", "USDCAD=X", "USDCHF=X", "USDSEK=X", "USDNOK=X"]


def _fred(sid: str) -> pd.Series:
    txt = requests.get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}", timeout=20).text
    df = pd.read_csv(io.StringIO(txt))
    df.columns = ["date", "value"]
    df["date"] = pd.to_datetime(df["date"], utc=True)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df.dropna().set_index("date")["value"]


def _fx_value_returns(src: YahooChartSource) -> pd.Series:
    cols = {}
    for c in DIRECT + INVERT:
        s = src.fetch_bars(Symbol(market="fx", kind="spot", code=c), START, END).set_index("ts")[
            "close"
        ]
        cols[c] = (1.0 / s) if c in INVERT else s
    px = pd.DataFrame(cols).sort_index()
    lp = np.log(px)
    sc = -(lp - lp.rolling(756, min_periods=252).mean())
    top = (sc.rank(axis=1, ascending=False) <= 3).astype(float)
    bot = (sc.rank(axis=1, ascending=True) <= 3).astype(float)
    return ((top / 3 - bot / 3).shift(1) * px.pct_change(fill_method=None)).sum(axis=1)


def main() -> None:
    src = YahooChartSource()
    tlt = src.fetch_bars(Symbol(market="us", kind="stock", code="TLT"), START, END).set_index("ts")[
        "close"
    ]
    close = tlt.to_frame("TLT")
    spread = _fred("T10Y3M").reindex(close.index, method="ffill")
    z = (spread - spread.rolling(756, min_periods=252).mean()) / spread.rolling(
        756, min_periods=252
    ).std()
    signal = z.clip(-1.0, 1.0).shift(1).to_frame("TLT")  # long duration when curve steep, causal

    def term_premium(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return bundle["signal"].reindex(bundle["close"].index).fillna(0.0)

    res = run_experiment(
        term_premium,
        {"close": close, "signal": signal},
        family="bond_carry",
        lookback=756,
        holding=21,
        n_trials=2,
        ledger_root=LedgerRoot.canonical(),
        exp_id="bond_carry",
    )
    print("\n" + format_report(res))

    # (1) timing alpha vs just bond beta?
    timed = res.detail["oos_returns"]
    bh = close["TLT"].pct_change(fill_method=None).reindex(timed.index)
    print("\n[timing vs buy-hold TLT, on the OOS window]")
    print(f"  term-premium timed : Sharpe {compute_metrics((1 + timed).cumprod()).sharpe:+.2f}")
    print(f"  buy-hold TLT       : Sharpe {compute_metrics((1 + bh).cumprod()).sharpe:+.2f}")

    # (2) sleeve check vs FX value + equity, plus crisis behaviour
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
    sleeves = {"equity": eq, "fx_value": _fx_value_returns(src), "bond_carry": timed}
    print("\n[correlation with existing sleeves]")
    print(correlation_matrix(sleeves).round(2).to_string())
    st = stress_correlation(sleeves, benchmark="equity", q=0.05)
    print(
        f"  calm mean corr {st['calm_mean_corr']:+.2f} -> stress {st['stress_mean_corr']:+.2f}"
        f"  (breakdown {st['breakdown']:+.2f})"
    )
    rb = regime_breakdown(timed)
    print(
        f"\n[crisis behaviour]  2008 {rb.loc['gfc_2008', 'total_return']:+.1%}"
        f"  COVID {rb.loc['covid_2020', 'total_return']:+.1%}"
    )


if __name__ == "__main__":
    main()
