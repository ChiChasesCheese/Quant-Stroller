"""Pin the zz1000 sleeve's TRUE baseline: same excess stream, sliced by window + per year.

paper_track_zz1000 reported excess-vs-equal-weight Sharpe ~0.86; zz1000_hedged reported 0.21 over
2015-2026. Same construction, same data — so the gap is the WINDOW (paper_track's aligned window
started later; this one includes the 2015-2017 microcap disaster). This computes ONE excess stream
(identical sleeve) and slices it by start-year + per-calendar-year, so the regime-dependence is
explicit and the "is it 0.2 or 0.9" question is settled honestly.

    scripts/fornax 'python research/zz1000_baseline_windows.py'
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.cost_model import cost_bps
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_panel

HOLD, FRAC, GROSS, PPY = 21, 0.1, 0.95, 243
CENTRAL = cost_bps("cn.stock", "central")


def excess_stream(fee_bps: float) -> pd.Series:
    p = cn_panel("zz1000")
    close = p.close.copy()
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    ret = close.pct_change(fill_method=None)
    score = pd.read_parquet(Path("research/data_cache") / "cn_zoo_score_zz1000.parquet")
    score.index = pd.DatetimeIndex(score.index).tz_localize(None)
    score = score.reindex(index=close.index, columns=close.columns).where(close.notna())
    ms = MarketStructure.from_market("cn.stock")
    keep = pd.Series(np.arange(len(score)) % HOLD == 0, index=score.index)
    n = score.notna().sum(axis=1)
    k = (n * FRAC).clip(lower=1).astype(int)
    w = score.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
    w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0) * GROSS
    w = ms.enforce(w.where(keep, np.nan).ffill().fillna(0.0), close)
    turn = w.diff().abs().sum(axis=1)
    book = ((w.shift(1) * ret).sum(axis=1) - turn * fee_bps / 1e4).dropna()
    bench = ret.mean(axis=1)
    return (book - bench.reindex(book.index).fillna(0.0)).dropna()


def sr(r: pd.Series) -> float:
    return (
        compute_metrics((1 + r).cumprod(), periods_per_year=PPY).sharpe
        if len(r) > 20
        else float("nan")
    )


def main() -> None:
    exc10 = excess_stream(10.0)
    exc_c = excess_stream(CENTRAL)
    print(
        f"full stream {exc10.index[0].date()} -> {exc10.index[-1].date()}  central={CENTRAL:.0f}bps"
    )

    print("\n=== excess-vs-equal-weight Sharpe by START year (cumulative to end) ===")
    print(f"  {'from':<8}{'@10bps':>9}{'@central':>10}{'n_days':>9}")
    for yr in range(2015, 2025):
        cut = pd.Timestamp(f"{yr}-01-01")
        a, b = exc10[exc10.index >= cut], exc_c[exc_c.index >= cut]
        print(f"  {yr}+   {sr(a):>+8.2f}{sr(b):>+9.2f}{len(b):>9}")

    print("\n=== per-CALENDAR-year Sharpe (@central) + annual excess return ===")
    print(f"  {'year':<6}{'Sharpe':>8}{'excess%':>9}{'n':>6}")
    for yr, g in exc_c.groupby(exc_c.index.year):
        ann = (1 + g).prod() - 1
        print(f"  {yr:<6}{sr(g):>+7.2f}{100 * ann:>+8.1f}%{len(g):>6}")

    # the two windows in question
    p18 = exc_c[exc_c.index >= pd.Timestamp("2018-01-01")]
    print("\n=== verdict ===")
    print(f"  full 2015+ @central: Sharpe {sr(exc_c):+.2f}  (the honest all-in number)")
    print(f"  2018+     @central: Sharpe {sr(p18):+.2f}  (the 'avoids 2015-2017' window)")


if __name__ == "__main__":
    main()
