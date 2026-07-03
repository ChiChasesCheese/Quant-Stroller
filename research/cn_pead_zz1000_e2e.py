"""Standalone PEAD/SUE event sleeve on zz1000 — the slow-information successor line.

Signal: PIT profit-growth surprise (pubDate-aligned inc_net_profit_year_on_year — known only
from the announcement date, no lookahead). Two pre-registered variants: LEVEL (rank of yoy
growth) and ACCEL (its change vs the prior announcement). Monthly top-decile long-only,
MarketStructure-enforced, excess vs the EW universe, decay split. n_trials=55 (cumulative).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_panel
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.stats import honesty_report

HOLD, FRAC, FEE = 21, 0.1, 20.0
N_TRIALS = 55


def main() -> None:
    p = cn_panel("zz1000")
    yoy = p.fundamental("inc_net_profit_year_on_year")  # BEFORE tz-strip (shares p.close's index)
    close = p.close.copy()
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    ret = close.pct_change(fill_method=None)
    yoy.index = close.index
    cov = float((yoy.notna() & close.notna()).to_numpy().sum()) / float(
        close.notna().to_numpy().sum()
    )
    print(f"universe {close.shape}, yoy member-coverage {cov:.1%}")

    accel = yoy - yoy.where(yoy.ne(yoy.shift(1))).ffill().shift(
        1
    )  # change vs prior announcement value
    ms = MarketStructure.from_market("cn.stock")
    keep = pd.Series(np.arange(len(close)) % HOLD == 0, index=close.index)
    bench_all = ret.mean(axis=1)

    for name, score in [("LEVEL", yoy), ("ACCEL", accel)]:
        s = score.where(close.notna())
        n = s.notna().sum(axis=1)
        k = (n * FRAC).clip(lower=1).astype(int)
        w = s.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
        w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
        w = ms.enforce(w.where(keep, np.nan).ffill().fillna(0.0), close)
        pnl = ((w.shift(1) * ret).sum(axis=1) - w.diff().abs().sum(axis=1) * FEE / 1e4).dropna()
        pnl = pnl[pnl.index >= "2015-01-01"]
        ex = pnl - bench_all.reindex(pnl.index).fillna(0.0)
        m = compute_metrics((1 + ex).cumprod(), periods_per_year=252)
        g = deflated_sharpe_gate(ex, n_trials=N_TRIALS, periods_per_year=252)
        hr = honesty_report(ex, n_trials=N_TRIALS, periods_per_year=252)
        yr = (1 + ex).groupby(ex.index.year).prod() - 1
        print(
            f"[{name}] EXC@{FEE:.0f}bps Sharpe {m.sharpe:+.2f} CAGR {100 * m.summary().get('cagr', 0):+.1f}% "
            f"MaxDD {100 * m.max_drawdown:.0f}% DSR {g.severity.value} signif {hr.significant}"
        )
        print("   ", "  ".join(f"{y}:{100 * v:+.0f}%" for y, v in yr.items()))


if __name__ == "__main__":
    main()
