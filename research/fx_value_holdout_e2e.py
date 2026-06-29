"""FX value out-of-design-period holdout — did the edge decay after publication?

The strongest non-time-machine check on a published factor: does it still work AFTER it
became widely known? G10 FX value entered the mainstream around 2012-2013 (Asness, Moskowitz
& Pedersen, "Value and Momentum Everywhere", JF 2013). If the edge is real and not arbitraged
away, the post-2013 holdout era should look like the pre-2013 design era; a collapse would be
the classic factor-decay / crowding signature.

Fixed params (lookback 756, frac 30%, holding 21) — no tuning per period. Full-sample
(gross) Sharpe per era; the SHAPE across time is the point.

    uv run python research/fx_value_holdout_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.sources.yahoo_chart_src import YahooChartSource

START, END = datetime(2003, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)
DIRECT = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X"]
INVERT = ["USDJPY=X", "USDCAD=X", "USDCHF=X", "USDSEK=X", "USDNOK=X"]


def _sharpe(r: pd.Series) -> float:
    r = r.dropna()
    return float(r.mean() / r.std() * np.sqrt(252)) if len(r) > 20 and r.std() > 0 else float("nan")


def main() -> None:
    src = YahooChartSource()
    cols = {}
    for c in DIRECT + INVERT:
        s = src.fetch_bars(Symbol(market="fx", kind="spot", code=c), START, END).set_index("ts")[
            "close"
        ]
        cols[c] = (1.0 / s) if c in INVERT else s
    px = pd.DataFrame(cols).sort_index()
    lp = np.log(px)
    score = -(lp - lp.rolling(756, min_periods=252).mean())
    top = (score.rank(axis=1, ascending=False) <= 3).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= 3).astype(float)
    ret = ((top / 3 - bot / 3).shift(1) * px.pct_change(fill_method=None)).sum(axis=1)
    ret.index = pd.to_datetime(ret.index)

    print("FX value Sharpe by sub-period (fixed params, gross):")
    for lo, hi in [(2004, 2007), (2008, 2011), (2012, 2015), (2016, 2019), (2020, 2025)]:
        seg = ret[(ret.index.year >= lo) & (ret.index.year <= hi)]
        print(f"  {lo}-{hi}   {_sharpe(seg):+.2f}")

    design = ret[ret.index.year <= 2012]  # pre-publication design era
    holdout = ret[ret.index.year >= 2013]  # post-publication holdout
    sd, sh = _sharpe(design), _sharpe(holdout)
    print(f"\n  design era (<=2012)   Sharpe {sd:+.2f}")
    print(f"  holdout  (>=2013)     Sharpe {sh:+.2f}")
    ratio = sh / sd if sd and not np.isnan(sd) else float("nan")
    verdict = (
        "SURVIVED — no decay"
        if ratio > 0.7
        else "DECAYED — weaker post-publication"
        if ratio > 0.2
        else "COLLAPSED post-publication"
    )
    print(f"  holdout / design = {ratio:.0%}  -> {verdict}")
    print("\n  A published factor that holds out-of-design-period is far harder to dismiss as")
    print("  in-sample fitting; a collapse would flag crowding / arbitrage. This is the best")
    print("  forward-ish evidence available without waiting for genuinely new data.")


if __name__ == "__main__":
    main()
