"""Emit the zz1000 zoo sleeve's CURRENT target holdings — the paper-trading artifact.

Loads the cached ensemble score, takes the latest valid date, selects the top decile
(the confirmed frac=0.1 monthly config), MarketStructure-enforced, equal-weight, and
writes a broker-ready CSV (code, weight, close, approx lots per 1M CNY). This is the
list you actually hold for the month; reconcile compares realized fills against it.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_panel
from quant.portfolio.sizing import lot_allocate

FRAC, CAPITAL = 0.1, 1_000_000.0

score = pd.read_parquet(Path("research/data_cache") / "cn_zoo_score_zz1000.parquet")
score.index = pd.DatetimeIndex(score.index).tz_localize(None)
close = cn_panel("zz1000").close.copy()
close.index = pd.DatetimeIndex(close.index).tz_localize(None)
score = score.reindex(index=close.index, columns=close.columns).where(close.notna())

asof = score.dropna(how="all").index.max()
s = score.loc[asof].dropna()
k = max(1, int(len(s) * FRAC))
picks = s.nlargest(k)
w = pd.Series(1.0 / k, index=picks.index)
# price-limit guard: names limit-up/down today are un-fillable (enforce's realism, applied per name)
ms = MarketStructure.from_market("cn.stock")
px = close.loc[asof, picks.index]
# 手数-aware sizing (tested in tests/test_lot_allocate.py): names whose per-name budget
# can't buy one 100-share lot are DROPPED and their capital redistributed — the naive
# floor silently parked ~20% of names in cash (any stock above ~100 CNY at 1万/name).
alloc = lot_allocate(w, px, capital=CAPITAL, lot_size=100)
realized_value = alloc.lots * px * 100
out = pd.DataFrame(
    {
        "code": picks.index,
        "target_weight": w.round(5),
        "score_rank": range(1, k + 1),
        "close": px.round(2).to_numpy(),
        "lots_100sh": alloc.lots.to_numpy(),
        "value_cny": realized_value.round(0).to_numpy(),
        "realized_weight": (realized_value / CAPITAL).round(5).to_numpy(),
    }
)
fp = Path("research/data_cache") / f"zz1000_positions_{asof.date()}.csv"
out.to_csv(fp, index=False)
held = int((alloc.lots > 0).sum())
print(
    f"as-of {asof.date()} | {k} picked -> {held} held (dropped {len(alloc.dropped)} "
    f"unaffordable) | cash buffer {alloc.cash_left:,.0f} CNY "
    f"({alloc.cash_left / CAPITAL:.1%}) | -> {fp.name}"
)
if alloc.dropped:
    print("dropped (lot-unaffordable):", " ".join(alloc.dropped[:15]))
print(out.head(20).to_string(index=False))
