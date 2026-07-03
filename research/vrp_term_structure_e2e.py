"""Term-structure-aware VRP overlay (C9 follow-up): does contango-gating beat plain VRP>0?

Plain VRP>0 (hold SPX while implied>realized, else cash) is the repo's one proven de-risk
overlay. Upgrade hypothesis: also require the vol term structure in contango (VIX3M/VIX>1,
calm regime); backwardation (inverted, stress) exits even when VRP>0. n_trials=70 cumulative.
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.experiment.stats import honesty_report

p = macro_panel(
    ["SPX", "VIX", "VIX3M"],
    datetime(2006, 1, 1, tzinfo=UTC),
    datetime(2026, 6, 25, tzinfo=UTC),
    store=MacroStore(root="market_data/macro"),
).ffill()
spx, vix, vix3m = p["SPX"], p["VIX"], p["VIX3M"]
ret = spx.pct_change(fill_method=None)
rv = ret.rolling(21).std() * np.sqrt(252) * 100  # realized vol, pct points
vrp = (vix.shift(1) - rv.shift(1)) > 0  # implied > realized, known at t-1
contango = (vix3m / vix).shift(1) > 1.0

variants = {
    "buy&hold": pd.Series(True, index=ret.index),
    "VRP>0 (proven)": vrp,
    "contango only": contango,
    "VRP>0 AND contango": vrp & contango,
}
for name, mask in variants.items():
    pnl = (ret * mask.reindex(ret.index).fillna(False)).dropna()
    m = compute_metrics((1 + pnl).cumprod(), periods_per_year=252)
    hr = honesty_report(pnl, n_trials=70, periods_per_year=252)
    yr = (1 + pnl).groupby(pnl.index.year).prod() - 1
    print(
        f"[{name:<18}] Sharpe {m.sharpe:+.2f} CAGR {100 * m.summary().get('cagr', 0):+.1f}% "
        f"MaxDD {100 * m.max_drawdown:.0f}% signif {hr.significant} "
        f"| 2008:{100 * yr.get(2008, np.nan):+.0f}% 2020:{100 * yr.get(2020, np.nan):+.0f}% 2022:{100 * yr.get(2022, np.nan):+.0f}%"
    )
