"""True event-window PEAD on zz1000: buy top-surprise announcers, hold 60 trading days.

Event = the pubDate-aligned yoy-profit value CHANGES (a new announcement, PIT). Qualify =
that day's cross-sectional yoy rank >= 0.8. Hold each qualifier 60 trading days (rolling
event book), equal-weight, MarketStructure-enforced, 20bps, excess vs EW universe.
n_trials=60 cumulative.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_panel
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.stats import honesty_report

HOLD, Q, FEE, N_TRIALS = 60, 0.8, 20.0, 60


def main() -> None:
    p = cn_panel("zz1000")
    yoy = p.fundamental("inc_net_profit_year_on_year")
    close = p.close.copy()
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    yoy.index = close.index
    ret = close.pct_change(fill_method=None)

    event = yoy.ne(yoy.shift(1)) & yoy.notna() & close.notna()
    rank = yoy.rank(axis=1, pct=True)
    qualify = (event & (rank >= Q)).astype(float)
    in_book = qualify.rolling(HOLD, min_periods=1).max().fillna(0.0)
    w = in_book.div(in_book.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    w = MarketStructure.from_market("cn.stock").enforce(w, close)

    pnl = ((w.shift(1) * ret).sum(axis=1) - w.diff().abs().sum(axis=1) * FEE / 1e4).dropna()
    pnl = pnl[pnl.index >= "2015-01-01"]
    ex = pnl - ret.mean(axis=1).reindex(pnl.index).fillna(0.0)
    m = compute_metrics((1 + ex).cumprod(), periods_per_year=252)
    g = deflated_sharpe_gate(ex, n_trials=N_TRIALS, periods_per_year=252)
    hr = honesty_report(ex, n_trials=N_TRIALS, periods_per_year=252)
    yr = (1 + ex).groupby(ex.index.year).prod() - 1
    print(
        f"[EVENT-PEAD 60d] EXC@{FEE:.0f}bps Sharpe {m.sharpe:+.2f} "
        f"CAGR {100 * m.summary().get('cagr', 0):+.1f}% MaxDD {100 * m.max_drawdown:.0f}% "
        f"DSR {g.severity.value} signif {hr.significant}"
    )
    print("   ", "  ".join(f"{y}:{100 * v:+.0f}%" for y, v in yr.items()))
    zoo = pd.read_parquet("research/data_cache/cn_zoo_books_zz1000.parquet")[
        "lo_excess_20bps"
    ].dropna()
    zoo.index = pd.DatetimeIndex(zoo.index).tz_localize(None)
    both = pd.DataFrame({"pead": ex, "zoo": zoo}).dropna()
    blend = 0.5 * both["pead"] + 0.5 * both["zoo"]
    print(
        f"    rho={both.corr().iloc[0, 1]:+.2f} | blend Sharpe "
        f"{compute_metrics((1 + blend).cumprod(), periods_per_year=252).sharpe:+.2f}"
    )


if __name__ == "__main__":
    main()
