"""Streamlit dashboard: pick a symbol, see bars + a quick backtest.

Run:
  uv run streamlit run src/quant/app/dashboard.py
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from quant.backtest.vbt_engine import VBTEngine
from quant.core.symbols import Symbol
from quant.data.storage.duckdb_store import DuckDBStore
from quant.strategy.sma_crossover import SmaCrossover

st.set_page_config(page_title="quant", layout="wide")
st.title("Quant Dashboard")

store = DuckDBStore()
symbols = store.symbols()

if not symbols:
    st.warning(
        "No symbols in DuckDB yet. Run `uv run quant ingest -s us.stock.AAPL --start 2023-01-01` first."
    )
    st.stop()

col1, col2, col3, col4 = st.columns(4)
with col1:
    sym_str = st.selectbox("Symbol", symbols)
with col2:
    fast = st.slider("SMA fast", 5, 60, 20)
with col3:
    slow = st.slider("SMA slow", 10, 200, 50)
with col4:
    engine = st.selectbox("Engine", ["vbt", "bt"])

sym = Symbol.parse(sym_str)
bars = store.read_bars(sym, "1d")
bars = bars.sort_values("ts").reset_index(drop=True)
bars["ts"] = pd.to_datetime(bars["ts"], utc=True)

st.caption(f"{len(bars)} bars  {bars['ts'].min().date()} → {bars['ts'].max().date()}")

fig = go.Figure()
fig.add_trace(
    go.Candlestick(
        x=bars["ts"],
        open=bars["open"],
        high=bars["high"],
        low=bars["low"],
        close=bars["close"],
        name=sym_str,
    )
)
fig.update_layout(height=420, xaxis_rangeslider_visible=False, margin=dict(l=0, r=0, t=10, b=0))
st.plotly_chart(fig, use_container_width=True)

if fast >= slow:
    st.error("fast must be < slow")
    st.stop()

strat = SmaCrossover(fast=fast, slow=slow)
ppy = 365 if sym.market == "crypto" else 252
if engine == "vbt":
    res = VBTEngine(init_cash=100_000).run(bars, strat, periods_per_year=ppy)
else:
    from quant.backtest.bt_engine import BTEngine

    res = BTEngine(init_cash=100_000).run(bars, strat, periods_per_year=ppy)

st.subheader(f"Backtest — SMA({fast},{slow})")
m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Total return", f"{res.total_return:.2%}")
m2.metric("CAGR", f"{res.cagr:.2%}")
m3.metric("Sharpe", f"{res.sharpe:.2f}")
m4.metric("Sortino", f"{res.sortino:.2f}")
m5.metric("Max DD", f"{res.max_drawdown:.2%}")

if len(res.equity):
    st.line_chart(res.equity, height=260)
