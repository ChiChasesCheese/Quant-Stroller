"""FX value parameter robustness — is the 0.61 lead a plateau or a knife-edge?

The Deflated Sharpe gate handles multiple-testing (how many strategies we tried). A separate,
equally important question for our one lead: is its Sharpe robust to the parameter choices, or
did we land on a lucky single point? This sweeps the FX value signal over a lookback x fraction
grid and prints the WHOLE surface. The honest read is the SHAPE, not the max: a broad plateau
(neighbours all decent) = robust; a lone spike surrounded by zeros = fragile/overfit. We do
NOT pick the best cell — that would be the data-mining the gate exists to prevent.

Full-sample Sharpe (gross) — the absolute level is optimistic vs the gated OOS 0.61, but the
SHAPE of the surface is what robustness is about.

    uv run python research/fx_value_robustness_e2e.py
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
LOOKBACKS = [378, 504, 756, 1008, 1260]  # 1.5y .. 5y mean-reversion window
FRACS = [0.2, 0.3, 0.4]


def _sharpe(px: pd.DataFrame, lookback: int, frac: float) -> float:
    lp = np.log(px)
    score = -(lp - lp.rolling(lookback, min_periods=lookback // 3).mean())
    k = max(1, round(px.shape[1] * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    ret = ((top / k - bot / k).shift(1) * px.pct_change(fill_method=None)).sum(axis=1).dropna()
    return float(ret.mean() / ret.std() * np.sqrt(252)) if ret.std() > 0 else 0.0


def main() -> None:
    src = YahooChartSource()
    cols = {}
    for c in DIRECT + INVERT:
        s = src.fetch_bars(Symbol(market="fx", kind="spot", code=c), START, END).set_index("ts")[
            "close"
        ]
        cols[c] = (1.0 / s) if c in INVERT else s
    px = pd.DataFrame(cols).sort_index()

    surface = np.array([[_sharpe(px, lb, fr) for fr in FRACS] for lb in LOOKBACKS])
    print("FX value full-sample Sharpe surface (rows = lookback days, cols = top/bottom frac):")
    print("  lookback " + "".join(f"{f'frac {fr:.0%}':>11}" for fr in FRACS))
    for lb, row in zip(LOOKBACKS, surface, strict=True):
        star = "  <- chosen (756/30%)" if lb == 756 else ""
        print(f"  {lb:>7}  " + "".join(f"{v:>11.2f}" for v in row) + star)

    flat = surface.flatten()
    plateau = float((flat > 0.40).mean())
    print(
        f"\n  surface: mean {flat.mean():.2f}  std {flat.std():.2f}  min {flat.min():.2f}  max {flat.max():.2f}"
    )
    print(f"  fraction of cells with Sharpe > 0.40: {plateau:.0%}")
    verdict = (
        "PLATEAU (robust)"
        if plateau >= 0.7 and flat.std() < 0.20
        else ("FRAGILE (knife-edge)" if plateau < 0.4 else "MIXED")
    )
    print(
        f"  robustness verdict: {verdict} — the lead is {'broad, not a lucky point' if plateau >= 0.7 else 'parameter-sensitive, treat with care'}."
    )


if __name__ == "__main__":
    main()
