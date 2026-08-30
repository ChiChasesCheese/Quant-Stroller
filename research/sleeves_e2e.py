"""Combine real strategy sleeves and quantify the diversification benefit.

Operationalizes the "building block" point: a single Sharpe-0.6 sleeve is unremarkable,
but the value of an uncorrelated, market-neutral one (G10 FX value) is what it does in a
portfolio. This runs three sleeves through run_experiment — FX value, FX carry, US equity
momentum — grabs each one's gated OOS returns (detail["oos_returns"]) and feeds them to
portfolio.sleeves.diversification_report. The headline is the CORRELATION matrix: FX value
is ~0-correlated with equity, so it genuinely diversifies.

    uv run python research/sleeves_e2e.py
"""

from __future__ import annotations

import io
from datetime import UTC, datetime

import numpy as np
import pandas as pd
import requests

from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.portfolio.sleeves import correlation_matrix, diversification_report

DIRECT = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X"]
INVERT = ["USDJPY=X", "USDCAD=X", "USDCHF=X", "USDSEK=X", "USDNOK=X"]
RATE = {
    "EURUSD=X": "IR3TIB01EZM156N",
    "GBPUSD=X": "IR3TIB01GBM156N",
    "AUDUSD=X": "IR3TIB01AUM156N",
    "NZDUSD=X": "IR3TIB01NZM156N",
    "USDJPY=X": "IR3TIB01JPM156N",
    "USDCAD=X": "IR3TIB01CAM156N",
    "USDCHF=X": "IR3TIB01CHM156N",
    "USDSEK=X": "IR3TIB01SEM156N",
    "USDNOK=X": "IR3TIB01NOM156N",
}
START, END = datetime(2003, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)
LED = LedgerRoot.canonical()


def _ls(score: pd.DataFrame, frac: float = 0.3) -> pd.DataFrame:
    k = max(1, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def _fred(sid: str) -> pd.Series:
    txt = requests.get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}", timeout=20).text
    df = pd.read_csv(io.StringIO(txt))
    df.columns = ["date", "value"]
    df["date"] = pd.to_datetime(df["date"], utc=True)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df.dropna().set_index("date")["value"]


def _oos(signal, bundle, family) -> pd.Series:  # type: ignore[no-untyped-def]
    res = run_experiment(
        signal,
        bundle,
        family=family,
        lookback=252,
        holding=21,
        n_trials=4,
        ledger_root=LED,
        exp_id=f"sleeve_{family}",
    )
    return res.detail["oos_returns"]


def main() -> None:
    src = YahooChartSource()
    spot = {}
    for c in DIRECT + INVERT:
        df = src.fetch_bars(Symbol(market="fx", kind="spot", code=c), START, END)
        spot[c] = (
            (1.0 / df.set_index("ts")["close"]) if c in INVERT else df.set_index("ts")["close"]
        )
    px = pd.DataFrame(spot).sort_index()
    rate = pd.DataFrame(
        {c: _fred(RATE[c]).reindex(px.index, method="ffill") for c in px.columns}, index=px.index
    ).shift(21)
    log_p = np.log(px)
    value = -(log_p - log_p.rolling(756, min_periods=252).mean())

    fx_value = _oos(lambda b: _ls(value.reindex(b["close"].index)), {"close": px}, "fx_value")
    fx_carry = _oos(lambda b: _ls(b["rate"]), {"close": px, "rate": rate}, "fx_carry")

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
    eq_mom = _oos(
        lambda b: _ls(b["close"].shift(21) / b["close"].shift(252) - 1), {"close": eq}, "eq_mom"
    )

    sleeves = {"fx_value": fx_value, "fx_carry": fx_carry, "eq_momentum": eq_mom}
    print("\n[correlation matrix of the gated OOS returns]")
    print(correlation_matrix(sleeves).round(2).to_string())
    rep = diversification_report(sleeves, scheme="inverse_vol")
    print("\n[per-sleeve Sharpe]")
    for k, v in rep["per_sleeve_sharpe"].items():  # type: ignore[union-attr]
        print(f"  {k:12} {v:+.2f}")
    print(f"\n  mean correlation : {rep['mean_correlation']:+.2f}")
    print(f"  combined Sharpe  : {rep['combined_sharpe']:+.2f}  (inverse-vol weighted)")
    print(f"  div ratio        : {rep['div_ratio']:.2f}  (combined / best single)")


if __name__ == "__main__":
    main()
