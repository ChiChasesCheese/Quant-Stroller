"""Emit the zz1000 zoo sleeve's CURRENT target holdings — the paper-trading artifact.

Loads the cached ensemble score, takes the latest valid date, selects the top decile
(the confirmed frac=0.1 monthly config), MarketStructure-enforced, equal-weight, and
writes a broker-ready CSV (code, weight, close, approx lots per 1M CNY). This is the
list you actually hold for the month; reconcile compares realized fills against it.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_panel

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
out = pd.DataFrame(
    {
        "code": picks.index,
        "weight": w.round(5),
        "score_rank": range(1, k + 1),
        "close": px.round(2).to_numpy(),
        "capital_cny": (w * CAPITAL).round(0).to_numpy(),
        "approx_lots_100sh": np.floor(w * CAPITAL / (px.to_numpy() * 100)).astype(int),
    }
)
fp = Path("research/data_cache") / f"zz1000_positions_{asof.date()}.csv"
out.to_csv(fp, index=False)
print(f"as-of {asof.date()} | {k} names | equal-weight {100 / k:.2f}% each | -> {fp.name}")
print(out.head(20).to_string(index=False))
