"""Pressure-test the CONFIRMED zz1000 microcap sleeve at its TRUE cost band.

The sleeve was gated/reported at 10bps. But microcaps are the THIN end of the A-share universe,
where the measured cost profile (quant.core.cost_model) puts one-way cost at central=20bps and
conservative=45bps — NOT 10. So the 1.39 excess was cleared at an optimistic cost. This sweeps
the champion (frac=0.1, monthly) across 10/20/30/45bps to see how much excess Sharpe survives
realistic microcap cost. Uses the same realized-turnover cost math as zz1000_practical_e2e.

    scripts/fornax 'python research/zz1000_truecost_e2e.py'
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.cost_model import cost_profile
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_panel
from quant.experiment.stats import honesty_report

HOLD = 21
FRAC = 0.1  # the champion practical config (~100 names)

score = pd.read_parquet(Path("research/data_cache") / "cn_zoo_score_zz1000.parquet")
score.index = pd.DatetimeIndex(score.index).tz_localize(None)
close = cn_panel("zz1000").close
close.index = pd.DatetimeIndex(close.index).tz_localize(None)
score = score.reindex(index=close.index, columns=close.columns).where(close.notna())
ret = close.pct_change(fill_method=None)
ms = MarketStructure.from_market("cn.stock")
keep = pd.Series(np.arange(len(score)) % HOLD == 0, index=score.index)

n = score.notna().sum(axis=1)
k = (n * FRAC).clip(lower=1).astype(int)
w = score.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
w = ms.enforce(w.where(keep, np.nan).ffill().fillna(0.0), close)
gross = (w.shift(1) * ret).sum(axis=1)
turnover = w.diff().abs().sum(axis=1)  # realized per-day turnover (already < 100%/period)
bench = ret.mean(axis=1)

p = cost_profile("cn.stock")
print(
    f"cost_profile(cn.stock): aggr={p.aggressive.total_bps:.0f} central={p.central.total_bps:.0f} "
    f"conserv={p.conservative.total_bps:.0f} bps one-way  |  avg daily turnover {turnover.mean():.4f}"
)
print(
    f"{'fee':>6} | {'EXC Sharpe':>10} {'EXC CAGR':>9} {'signif':>7} | {'ABS Sharpe':>10} {'ABS CAGR':>9}"
)
print("-" * 62)
for fee in (10.0, 20.0, 30.0, 45.0):
    pnl = (gross - turnover * fee / 1e4).dropna()
    pnl = pnl[pnl.index >= score.dropna(how="all").index.min()]
    exc = (pnl - bench.reindex(pnl.index).fillna(0.0)).dropna()
    ma = compute_metrics((1 + pnl).cumprod(), periods_per_year=252)
    me = compute_metrics((1 + exc).cumprod(), periods_per_year=252)
    hr = honesty_report(exc, n_trials=50, periods_per_year=252)
    tag = {10: "(as-reported)", 20: "(central)", 45: "(conservative)"}.get(int(fee), "")
    print(
        f"{fee:>5.0f}b | {me.sharpe:>+10.2f} {100 * me.summary().get('cagr', 0):>+8.1f}% "
        f"{hr.significant!s:>7} | {ma.sharpe:>+10.2f} {100 * ma.summary().get('cagr', 0):>+8.1f}%  {tag}"
    )
