"""1M-CNY practical variant of the surviving zz1000 monthly sleeve (cached score, cheap).

frac=0.1 (~100 names, 1万/name at 1M) vs the backtested 0.2 (~200 names), 10/20bps,
absolute AND excess yearly tables — answers "how does MY money actually run".
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_panel
from quant.experiment.stats import honesty_report

HOLD = 21
score = pd.read_parquet(Path("research/data_cache") / "cn_zoo_score_zz1000.parquet")
score.index = pd.DatetimeIndex(score.index).tz_localize(None)
close = cn_panel("zz1000").close
close.index = pd.DatetimeIndex(close.index).tz_localize(None)
score = score.reindex(index=close.index, columns=close.columns).where(close.notna())
ret = close.pct_change(fill_method=None)
ms = MarketStructure.from_market("cn.stock")
keep = pd.Series(np.arange(len(score)) % HOLD == 0, index=score.index)


def run(frac: float, fee: float) -> None:
    n = score.notna().sum(axis=1)
    k = (n * frac).clip(lower=1).astype(int)
    w = score.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
    w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    w = ms.enforce(w.where(keep, np.nan).ffill().fillna(0.0), close)
    pnl = ((w.shift(1) * ret).sum(axis=1) - w.diff().abs().sum(axis=1) * fee / 1e4).dropna()
    pnl = pnl[pnl.index >= score.dropna(how="all").index.min()]
    bench = ret.mean(axis=1).reindex(pnl.index).fillna(0.0)
    for tag, p in [("ABS", pnl), ("EXC", pnl - bench)]:
        m = compute_metrics((1 + p).cumprod(), periods_per_year=252)
        hr = honesty_report(p, n_trials=50, periods_per_year=252)
        yr = (1 + p).groupby(p.index.year).prod() - 1
        print(
            f"frac={frac} fee={fee:.0f}bps [{tag}] Sharpe {m.sharpe:+.2f} CAGR {100 * m.summary().get('cagr', 0):+.1f}% "
            f"MaxDD {100 * m.max_drawdown:.0f}% signif {hr.significant}"
        )
        print("   ", "  ".join(f"{y}:{100 * v:+.0f}%" for y, v in yr.items()))


for frac in (0.1, 0.05):
    for fee in (10.0, 20.0):
        run(frac, fee)

# levered variant: 1.5x margin on the frac=0.1 abs book, 6%/yr financing (融资融券现实参数)
n = score.notna().sum(axis=1)
k = (n * 0.1).clip(lower=1).astype(int)
w = score.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
w = ms.enforce(w.where(keep, np.nan).ffill().fillna(0.0), close)
base = ((w.shift(1) * ret).sum(axis=1) - w.diff().abs().sum(axis=1) * 10 / 1e4).dropna()
for lev in (1.5, 2.0):
    p_l = (lev * base - (lev - 1) * 0.06 / 252).dropna()
    m = compute_metrics((1 + p_l).cumprod(), periods_per_year=252)
    yr = (1 + p_l).groupby(p_l.index.year).prod() - 1
    print(
        f"LEV {lev}x @10bps [ABS] Sharpe {m.sharpe:+.2f} CAGR {100 * m.summary().get('cagr', 0):+.1f}% MaxDD {100 * m.max_drawdown:.0f}%"
    )
    print("   ", "  ".join(f"{y}:{100 * v:+.0f}%" for y, v in yr.items()))
