"""FX cross-sectional carry (BACKLOG C1, P0) on the cached G10 crosses.

PROXY DISCLAIMER: no interest-rate table -> realized-carry proxy = trailing 252d mean log
return (forward drift; overlaps TSMOM — the rho table below is the point). EUR/CHF-family
excluded during the SNB floor (2011-09..2015-01). Monthly LS top/bottom quintile, 5bps.
n_trials=65 cumulative.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.stats import honesty_report

HOLD, FRAC, FEE, N_TRIALS = 21, 0.2, 5.0, 65

fx = pd.read_parquet(Path("research/data_cache") / "fx_g10_close.parquet")
fx.index = pd.DatetimeIndex(fx.index).tz_localize(None)
# SNB floor: CHF crosses are a fake peg 2011-09..2015-01 — blacklist the window
chf = [c for c in fx.columns if "CHF" in c]
fx.loc["2011-09-06":"2015-01-15", chf] = np.nan

ret = np.log(fx).diff()
carry = ret.rolling(252).mean()  # realized-carry proxy (drift)
score = carry.where(fx.notna())
n = score.notna().sum(axis=1)
k = (n * FRAC).clip(lower=1).astype(int)
long = score.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
short = score.rank(axis=1, ascending=True).le(k, axis=0).astype(float)
w = long.div(long.sum(axis=1).replace(0, np.nan), axis=0) - short.div(
    short.sum(axis=1).replace(0, np.nan), axis=0
)
w = w.fillna(0.0)
keep = pd.Series(np.arange(len(w)) % HOLD == 0, index=w.index)
w = w.where(keep, np.nan).ffill().fillna(0.0)
pnl = (
    (w.shift(1) * fx.pct_change(fill_method=None)).sum(axis=1)
    - w.diff().abs().sum(axis=1) * FEE / 1e4
).dropna()
m = compute_metrics((1 + pnl).cumprod(), periods_per_year=252)
g = deflated_sharpe_gate(pnl, n_trials=N_TRIALS, periods_per_year=252)
hr = honesty_report(pnl, n_trials=N_TRIALS, periods_per_year=252)
yr = (1 + pnl).groupby(pnl.index.year).prod() - 1
print(
    f"[FX-CARRY proxy] Sharpe {m.sharpe:+.2f} CAGR {100 * m.summary().get('cagr', 0):+.1f}% "
    f"MaxDD {100 * m.max_drawdown:.0f}% skew {pnl.skew():+.1f} DSR {g.severity.value} signif {hr.significant}"
)
crisis = {y: round(100 * yr.get(y, np.nan), 0) for y in (2008, 2020, 2022)}
print(
    "    crisis years:",
    crisis,
    "| full:",
    "  ".join(f"{y}:{100 * v:+.0f}%" for y, v in yr.items() if y >= 2015),
)
