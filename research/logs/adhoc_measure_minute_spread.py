"""Ad-hoc, one-off measurement for qs-uci7: real 1m Corwin-Schultz half-spread vs the
committed daily us.stock central spread (2.0 bps) — evidence for the minute cost_profile tier.
Not a permanent script; kept in research/logs/ for provenance, not wired into any pipeline."""

import sys
from datetime import UTC, datetime, timedelta

import numpy as np

sys.path.insert(0, "src")
from quant.backtest.costs import corwin_schultz_spread_bps, sqrt_impact_bps
from quant.core.symbols import Symbol
from quant.data.sources.eodhd_intraday_src import EODHDIntradaySource

src = EODHDIntradaySource()
end = datetime.now(UTC)
start = end - timedelta(days=55)  # within EODHD 1m ~120d depth, keep request modest

# recorded daily us.stock impact (bps) at the recorded clips, for comparison:
#   aggressive $100k -> 0.1bps | central $1M -> 0.6bps | conservative $10M -> 1.5bps
CLIPS = {"aggressive": 1e5, "central": 1e6, "conservative": 1e7}

SYMS = ["us.stock.SPY", "us.stock.AAPL", "crypto.spot.BTC/USDT", "crypto.spot.ETH/USDT"]

for full_sym in SYMS:
    sym = Symbol.parse(full_sym)
    ticker = sym.code.replace("/", "_")
    df = src.fetch_bars(sym, start, end, timeframe="1m")
    if df.empty:
        print(ticker, "NO DATA")
        continue
    df = df.set_index("ts")
    high = df[["high"]].rename(columns={"high": ticker})
    low = df[["low"]].rename(columns={"low": ticker})
    close = df[["close"]].rename(columns={"close": ticker})
    volume = df[["volume"]].rename(columns={"volume": ticker})
    # rolling window in BARS: 21 minutes (matches the daily estimator's 21-*day* window,
    # rescaled to the minute grid) — not 21 days.
    sp = corwin_schultz_spread_bps(high, low, window=21, min_bps=0.0)
    vals = sp[ticker].replace([np.inf, -np.inf], np.nan).dropna()
    print(f"{ticker}: n_bars={len(df)} date_range={df.index.min()}..{df.index.max()}")
    print(
        f"  1m CS half-spread bps: p10={vals.quantile(0.10):.2f} p50={vals.quantile(0.50):.2f} "
        f"p90={vals.quantile(0.90):.2f} mean={vals.mean():.2f}"
    )
    for label, clip in CLIPS.items():
        # adv_window=21 minutes (per-minute ADV, NOT daily ADV) -- this is the honest
        # re-derivation: same clip size, but participation measured against the
        # liquidity actually available in a 1-minute bar, not a full day.
        imp = sqrt_impact_bps(close, volume, aum=clip, adv_window=21, sigma_window=21)
        iv = imp[ticker].replace([np.inf, -np.inf], np.nan).dropna()
        print(
            f"  1m sqrt-impact @ {label} (${clip:,.0f}, per-MINUTE ADV): "
            f"p50={iv.quantile(0.50):.2f} p90={iv.quantile(0.90):.2f} bps"
        )
