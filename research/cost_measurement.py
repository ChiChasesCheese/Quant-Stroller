"""Measure REAL transaction cost per market from the bars we already have.

Best-practice decomposition (never one lumped number):

    one-way cost bps = deterministic_fee (schedule) + spread (MEASURED) + size_impact (your clip)

- fee: exchange/broker schedule, from config/markets/<m>.yaml (a KNOWN constant).
- spread: Corwin-Schultz (2012) half-spread recovered from daily HIGH/LOW — this is the
  part we *measure* from data. We report its cross-name distribution (p10/p50/p90); CS is
  known to OVERSTATE for mega-liquid names (its vol-correction is imperfect), so its median
  is a conservative-ish spread and its p10 approaches the true floor for the most liquid.
- impact: square-root law at an assumed clip size — the knob that separates aggressive
  (tiny clip) from conservative (large clip). Reported separately, not folded into "spread".

From the measured spread distribution + the fee schedule we build the triple the user asked
for, per market:
    aggressive   = fee_floor      + spread_p10 + impact(small clip)   -> optimistic / mega-liquid
    central      = fee_typical    + spread_p50 + impact(normal clip)  -> realistic median name
    conservative = fee_full       + spread_p90 + impact(large clip)   -> thin names / stress

Runs the same code on any market's bars. US reads the committed market_data/ baseline (local);
A-share reads fornax jqdata via cn_panel (run through scripts/fornax). Crypto/FX printed from
schedule with a note (FX high-low daily range dwarfs its ~1-2bp dealer spread, so CS is
meaningless there — FX cost is the dealer quote, taken from the schedule).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.costs import corwin_schultz_spread_bps, sqrt_impact_bps


def spread_distribution(high: pd.DataFrame, low: pd.DataFrame) -> dict[str, float]:
    """Cross-name distribution of the (per-name, time-median) Corwin-Schultz half-spread, bps."""
    hs = corwin_schultz_spread_bps(high, low, window=21, min_bps=0.0)
    per_name = hs.replace([np.inf, -np.inf], np.nan).median(axis=0).dropna()
    if per_name.empty:
        return {}
    return {
        "n_names": int(per_name.size),
        "p10": float(per_name.quantile(0.10)),
        "p50": float(per_name.quantile(0.50)),
        "p90": float(per_name.quantile(0.90)),
        "max": float(per_name.max()),
    }


def impact_at_clip(
    close: pd.DataFrame, volume: pd.DataFrame, *, clip_usd: float
) -> dict[str, float]:
    """Median square-root impact (bps) across names for a given clip size in quote-ccy."""
    imp = sqrt_impact_bps(close, volume, aum=clip_usd).replace([np.inf, -np.inf], np.nan)
    per_name = imp.median(axis=0).dropna()
    if per_name.empty:
        return {}
    return {"p50": float(per_name.median()), "p90": float(per_name.quantile(0.90))}


def report(label: str, high, low, close, volume, *, clip_small, clip_large) -> None:
    sp = spread_distribution(high, low)
    im_s = impact_at_clip(close, volume, clip_usd=clip_small)
    im_l = impact_at_clip(close, volume, clip_usd=clip_large)
    print(f"\n===== {label} =====")
    if not sp:
        print("  (no spread data)")
        return
    print(f"  names={sp['n_names']}  measured half-spread (Corwin-Schultz), bps:")
    print(f"    p10={sp['p10']:.2f}  p50={sp['p50']:.2f}  p90={sp['p90']:.2f}  max={sp['max']:.1f}")
    print(
        f"  sqrt-impact bps: clip ${clip_small:,.0f} p50={im_s.get('p50', 0):.2f} | "
        f"clip ${clip_large:,.0f} p50={im_l.get('p50', 0):.2f} p90={im_l.get('p90', 0):.2f}"
    )


def load_us() -> tuple:
    from datetime import UTC, datetime

    from quant.core.symbols import Symbol
    from quant.data.ingest import load_bars
    from quant.data.storage.csv_store import CsvBarStore

    syms = [
        "SPY",
        "QQQ",
        "IWM",
        "DIA",
        "XLB",
        "XLE",
        "XLF",
        "XLI",
        "XLK",
        "XLP",
        "XLU",
        "XLV",
        "XLY",
        "AAPL",
        "MSFT",
        "JPM",
        "NVDA",
        "GOOGL",
        "AMZN",
        "META",
        "XOM",
        "JNJ",
        "V",
        "TLT",
        "GLD",
    ]
    store = CsvBarStore()
    start, end = datetime(2010, 1, 1, tzinfo=UTC), datetime(2026, 6, 25, tzinfo=UTC)
    h, lo, c, v = {}, {}, {}, {}
    for s in syms:
        df = load_bars(Symbol.parse(f"us.stock.{s}"), start, end, store=store)
        if df.empty:
            continue
        df = df.set_index("ts")
        h[s], lo[s], c[s], v[s] = df["high"], df["low"], df["close"], df["volume"]
    return (pd.DataFrame(h), pd.DataFrame(lo), pd.DataFrame(c), pd.DataFrame(v))


def load_cn() -> tuple:
    from quant.data.cn_ashare import cn_ohlcv_panels

    p = cn_ohlcv_panels("hs300+zz500")
    return (p["high"], p["low"], p["close"], p["volume"])


def main() -> None:
    import sys

    which = sys.argv[1] if len(sys.argv) > 1 else "us"
    if which == "us":
        h, lo, c, v = load_us()
        report("US equity/ETF (market_data baseline)", h, lo, c, v, clip_small=1e5, clip_large=1e7)
    elif which == "cn":
        h, lo, c, v = load_cn()
        report("A-share HS300+ZZ500 (fornax jqdata)", h, lo, c, v, clip_small=1e5, clip_large=1e7)


if __name__ == "__main__":
    main()
