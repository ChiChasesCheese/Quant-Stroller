"""Ad-hoc, one-off measurement for qs-uci7: crypto weekend/off-peak vs weekday-daytime
1m spread — evidence for a crypto-specific liquidity-cycle premium (crypto has no
exchange-open U-shape since it's 24/7, but liquidity still cycles with session overlap).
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
start = end - timedelta(days=45)

for full_sym in ["crypto.spot.BTC/USDT", "crypto.spot.ETH/USDT"]:
    sym = Symbol.parse(full_sym)
    ticker = sym.code.replace("/", "_")
    df = src.fetch_bars(sym, start, end, timeframe="1m")
    if df.empty:
        continue
    df = df.set_index("ts")
    dow = df.index.dayofweek  # 5=Sat, 6=Sun (UTC)
    weekend = dow >= 5
    high = df[["high"]].rename(columns={"high": ticker})
    low = df[["low"]].rename(columns={"low": ticker})
    sp = corwin_schultz_spread_bps(high, low, window=5, min_bps=0.0)[ticker].replace(
        [np.inf, -np.inf], np.nan
    )
    print(
        f"{ticker}: weekday={sp[~weekend].mean():.2f}  weekend={sp[weekend].mean():.2f}  "
        f"ratio={sp[weekend].mean() / sp[~weekend].mean():.2f}x  full={sp.mean():.2f} bps"
    )
