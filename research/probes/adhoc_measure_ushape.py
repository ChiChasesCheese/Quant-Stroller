"""Ad-hoc, one-off measurement for qs-uci7: intraday U-shape spread (open/close vs midday)
on real 1m bars — evidence for why minute-frequency trading pays a spread premium even
though the whole-day average CS spread is not obviously higher than the daily estimate.
Not a permanent script; kept in research/logs/ for provenance."""

import sys
from datetime import UTC, datetime, timedelta

import numpy as np

sys.path.insert(0, "src")
from quant.backtest.costs import corwin_schultz_spread_bps
from quant.core.symbols import Symbol
from quant.data.sources.eodhd_intraday_src import EODHDIntradaySource

src = EODHDIntradaySource()
end = datetime.now(UTC)
start = end - timedelta(days=55)

for ticker in ["SPY", "AAPL"]:
    sym = Symbol.parse(f"us.stock.{ticker}")
    df = src.fetch_bars(sym, start, end, timeframe="1m")
    if df.empty:
        continue
    df = df.set_index("ts")
    tod = df.index.tz_convert("America/New_York").time
    minutes = np.array([t.hour * 60 + t.minute for t in tod])
    open_win = (minutes >= 9 * 60 + 30) & (minutes < 10 * 60)  # first 30 min
    close_win = (minutes >= 15 * 60 + 30) & (minutes < 16 * 60)  # last 30 min
    mid_win = (minutes >= 11 * 60) & (minutes < 14 * 60)  # midday calm window
    high = df[["high"]].rename(columns={"high": ticker})
    low = df[["low"]].rename(columns={"low": ticker})
    sp = corwin_schultz_spread_bps(high, low, window=5, min_bps=0.0)[ticker].replace(
        [np.inf, -np.inf], np.nan
    )
    print(
        f"{ticker}: open30={sp[open_win].mean():.2f}  mid={sp[mid_win].mean():.2f}  "
        f"close30={sp[close_win].mean():.2f}  full={sp.mean():.2f} bps (window=5min)"
    )
