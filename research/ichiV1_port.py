"""Port of the freqtrade ``ichiV1`` strategy — proof the framework runs a real
freqtrade strategy (signal + Ichimoku/EMA/Heikin-Ashi indicators + its minimal_roi
/ stoploss exit management) end-to-end and backtests it honestly.

Indicators via the [ta] extra (TA-Lib + technical), exactly as the original; exit
management via quant.strategy.exits (ichiV1's ROI table + -27.5% stop); multi-pair
via quant.backtest.exit_backtest.run_universe. Crypto 5m (24/7, so no market-
structure layer needed). Live fetch — needs EODHD_API_KEY + `brew install ta-lib`.

    uv run python research/ichiV1_port.py
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from functools import reduce

import numpy as np
import pandas as pd
import talib
import technical.indicators as ftt

from quant.backtest.exit_backtest import run_universe
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.sources.eodhd_intraday_src import EODHDIntradaySource
from quant.data.storage.intraday_store import IntradayStore
from quant.strategy.exits import ExitPolicy

PAIRS = ["crypto.spot.BTC/USDT", "crypto.spot.ETH/USDT", "crypto.spot.SOL/USDT"]
DAYS = 180
# ichiV1's declared exit management (verbatim).
POLICY = ExitPolicy(minimal_roi={0: 0.059, 10: 0.037, 41: 0.012, 114: 0.0}, stoploss=-0.275)
BUY = {"above_senkou": 1, "bullish": 6, "fan_shift": 3, "min_fan_gain": 1.002}


def heikin_ashi(df: pd.DataFrame) -> pd.DataFrame:
    ha_close = (df["open"] + df["high"] + df["low"] + df["close"]) / 4
    ha_open = np.empty(len(df))
    ha_open[0] = (df["open"].iloc[0] + df["close"].iloc[0]) / 2
    for i in range(1, len(df)):
        ha_open[i] = (ha_open[i - 1] + ha_close.iloc[i - 1]) / 2
    ha_open_s = pd.Series(ha_open, index=df.index)
    ha_high = pd.concat([df["high"], ha_open_s, ha_close], axis=1).max(axis=1)
    ha_low = pd.concat([df["low"], ha_open_s, ha_close], axis=1).min(axis=1)
    return pd.DataFrame({"open": ha_open_s, "high": ha_high, "low": ha_low, "close": ha_close})


def _crossed_below(a: pd.Series, b: pd.Series) -> pd.Series:
    return (a < b) & (a.shift(1) >= b.shift(1))


def ichiv1_signals(bars: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Return (entries, exits) booleans aligned to bars.index — ichiV1 verbatim."""
    df = bars.set_index("ts") if "ts" in bars.columns else bars.copy()
    close = df["close"]
    ha = heikin_ashi(df)

    def ema(s: pd.Series, n: int) -> pd.Series:
        return pd.Series(talib.EMA(np.asarray(s, dtype=float), timeperiod=n), index=df.index)

    periods = {"5m": 1, "15m": 3, "30m": 6, "1h": 12, "2h": 24, "4h": 48, "6h": 72, "8h": 96}
    tclose = {k: (close if v == 1 else ema(close, v)) for k, v in periods.items()}
    topen = {k: (ha["open"] if v == 1 else ema(ha["open"], v)) for k, v in periods.items()}

    fan = tclose["1h"] / tclose["8h"]
    fan_gain = fan / fan.shift(1)

    ich = ftt.ichimoku(
        df, conversion_line_period=20, base_line_periods=60, laggin_span=120, displacement=30
    )
    senkou_a = pd.Series(ich["senkou_span_a"], index=df.index)
    senkou_b = pd.Series(ich["senkou_span_b"], index=df.index)

    conds = []
    # trend above the cloud (level 1: 5m)
    conds += [tclose["5m"] > senkou_a, tclose["5m"] > senkou_b]
    # trends bullish (level 6: 5m..4h)
    for k in ["5m", "15m", "30m", "1h", "2h", "4h"][: BUY["bullish"]]:
        conds.append(tclose[k] > topen[k])
    # fan magnitude rising
    conds += [fan_gain >= BUY["min_fan_gain"], fan > 1]
    for x in range(BUY["fan_shift"]):
        conds.append(fan.shift(x + 1) < fan)
    entries = reduce(lambda a, b: a & b, conds).fillna(False)

    exits = _crossed_below(tclose["5m"], tclose["2h"]).fillna(False)
    return entries, exits


def main() -> None:
    end = datetime.now(tz=UTC)
    panels: dict[str, dict] = {}
    for sym in PAIRS:
        bars = load_bars(
            Symbol.parse(sym),
            start=end - timedelta(days=DAYS),
            end=end,
            timeframe="5m",
            source=EODHDIntradaySource(),
            store=IntradayStore(),
        )
        if len(bars) < 2000:
            print(f"{sym}: only {len(bars)} bars (need EODHD_API_KEY / ta-lib). skipped")
            continue
        entries, exits = ichiv1_signals(bars)
        panels[sym] = {"entries": entries, "exits": exits, "bars": bars.set_index("ts")}
        print(f"{sym}: {len(bars)} 5m bars, {int(entries.sum())} entry signals")

    if not panels:
        print(
            "\nno data — aborting (set EODHD_API_KEY, `brew install ta-lib`, uv sync --extra ta)."
        )
        return

    agg = run_universe(panels, POLICY, cost_bps=6.0)  # ~6bps/leg crypto taker+slippage
    s = agg.stats
    print(f"\n=== ichiV1 port — {len(panels)} pairs, 5m, ichiV1 ROI/stop, 6bps/leg ===")
    print(
        f"trades {s['n_trades']}  win% {s['win_rate']:.0%}  total {s['total_return']:+.1%}  "
        f"avg/trade {s['avg_ret']:+.2%}  PF {s['profit_factor']:.2f}  MaxDD {s['max_drawdown']:+.1%}"
    )
    reasons = agg.trades["reason"].value_counts().to_dict()
    print(f"exit reasons: {reasons}")
    print(
        "\n(Proof the framework runs a real freqtrade strategy end-to-end: its "
        "indicators + signal + minimal_roi/stoploss exit management + multi-pair. "
        "The number is whatever it is — this validates the path, not an edge.)"
    )


if __name__ == "__main__":
    main()
