"""Cross-sectional FX short-horizon reversal on G10 vs USD — BACKLOG C5.

The reversal cousin of ``fx_momentum_e2e.py``: over 5-10 days the strongest currencies
partially give back and the weakest bounce, so rank the nine G10 currencies by trailing
short-horizon return and go LONG the losers / SHORT the winners (dollar-neutral). FX spreads
are far tighter than single-stock spreads, which is exactly why reversal — a high-turnover
signal that dies on cost — is more credible here than in equities.

The whole point of C5 is the COST-SENSITIVITY TABLE. A short-lookback reversal rebalances
constantly, so the honest question is not "is the gross signal there" but "at what per-side
cost does it die". G10 majors run ~0.5-1 bp/side; the table sweeps 0 -> 5 bps so the reader
sees the break-even, not a single flattering number.

Same quote-convention normalization as fx_momentum (every series = foreign value in USD).
Window starts mid-2015 to clear the Jan-2015 SNB EUR/CHF de-peg dislocation (a 5-day reversal
would otherwise short the CHF spike and book a fiction).

    uv run python research/fx_reversal_e2e.py
"""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.experiment.harness import run_experiment

# G10 vs USD; USDxxx=X pairs are inverted to share one orientation (foreign value in USD).
PAIRS = [
    "EURUSD=X",
    "GBPUSD=X",
    "AUDUSD=X",
    "NZDUSD=X",
    "USDJPY=X",
    "USDCAD=X",
    "USDCHF=X",
    "USDSEK=X",
    "USDNOK=X",
]
START = datetime(2015, 6, 1, tzinfo=UTC)  # clear of the Jan-2015 SNB CHF de-peg dislocation
END = datetime(2025, 6, 1, tzinfo=UTC)
COSTS_BPS = [0.0, 0.5, 1.0, 2.0, 5.0]  # per side; G10 majors ~0.5-1 bp


def _foreign_ccy(code: str) -> str:
    pair = code.replace("=X", "")
    base, quote = pair[:3], pair[3:]
    return quote if base == "USD" else base


def normalized_close(src: YahooChartSource, code: str) -> pd.Series | None:
    bars = src.fetch_bars(Symbol("fx", "spot", code), start=START, end=END)
    if bars.empty:
        return None
    close = bars.set_index("ts")["close"].astype(float)
    if code.startswith("USD"):
        close = 1.0 / close  # invert -> USD per 1 unit foreign
    return close.rename(_foreign_ccy(code))


def load_fx_panel(src: YahooChartSource) -> pd.DataFrame:
    series: dict[str, pd.Series] = {}
    for code in PAIRS:
        s = normalized_close(src, code)
        if s is not None:
            series[str(s.name)] = s
    return pd.DataFrame(series).sort_index().dropna(how="any")


def fx_reversal(bundle: dict[str, pd.DataFrame], *, lookback: int = 5, k: int = 3) -> pd.DataFrame:
    """Dollar-neutral cross-sectional FX reversal: long the bottom-k / short the top-k by
    trailing ``lookback``-day return, equal-weight within each leg, gross 1.0, net 0.0.

    Causal — the trailing return at t reads prices through t only and the rank is row-local,
    so truncating future bars never rewrites a past weight."""
    close = bundle["close"]
    ret = close / close.shift(lookback) - 1.0
    losers = (ret.rank(axis=1, ascending=True) <= k).astype(float)  # long recent losers
    winners = (ret.rank(axis=1, ascending=False) <= k).astype(float)  # short recent winners
    w_long = losers.div(losers.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    w_short = winners.div(winners.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    return (w_long - w_short) * 0.5


def main() -> None:
    src = YahooChartSource()
    close = load_fx_panel(src)
    print(
        f"normalized G10 FX panel {close.shape}  {close.index[0].date()} .. {close.index[-1].date()}"
    )
    print(f"currencies (foreign value in USD): {', '.join(close.columns)}\n")

    # two genuine reversal lookbacks are the trials; the cost sweep is sensitivity on each.
    print(f"{'lookback':>9} {'cost bps':>9} {'Sharpe':>8} {'verdict':>8}")
    print("-" * 38)
    with tempfile.TemporaryDirectory() as d:
        for lb in (5, 10):
            for cost in COSTS_BPS:
                res = run_experiment(
                    lambda b, _lb=lb: fx_reversal(b, lookback=_lb),
                    {"close": close},
                    family="fx_reversal",
                    lookback=lb,
                    holding=lb,
                    n_trials=2,  # two lookbacks; cost levels are sensitivity, not separate trials
                    ledger_root=Path(d),
                    fee_bps=cost,
                    market="fx.spot",
                    use_ledger_trials=False,
                    exp_id=f"fx_rev_lb{lb}_c{cost}",
                )
                print(f"{lb:>9} {cost:>9.1f} {res.sharpe:>+8.2f} {res.verdict:>8}")
            print()

    print(
        "reading it: FX reversal only counts if it clears the gate at a REALISTIC G10 cost "
        "(~0.5-1 bp/side). Watch where the Sharpe crosses zero — if it needs ~0 cost to survive, "
        "it's the same turnover-vs-cost death as equity reversal, just with a tighter spread."
    )


if __name__ == "__main__":
    main()
