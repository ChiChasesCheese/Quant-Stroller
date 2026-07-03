"""PBO + block-Sharpe battery on the confirmed zz1000 zoo sleeve (the last unclaimed caveat).

PBO: the real thing — 6 config return streams (frac 0.05/0.1/0.2 x hold 5/21, excess @20bps)
through probability_of_backtest_overfitting (does the IS winner reverse OOS?). Block Sharpe:
the champion's Sharpe across contiguous sub-blocks (honest label: full CPCV would refit the
ridge per split, ~20h — the fixed-stream block distribution is the affordable robustness cut).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.market_structure import MarketStructure
from quant.data.cn_ashare import cn_panel
from quant.experiment.overfitting import probability_of_backtest_overfitting

FEE = 20.0


def main() -> None:
    score = pd.read_parquet(Path("research/data_cache") / "cn_zoo_score_zz1000.parquet")
    score.index = pd.DatetimeIndex(score.index).tz_localize(None)
    close = cn_panel("zz1000").close.copy()
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    score = score.reindex(index=close.index, columns=close.columns).where(close.notna())
    ret = close.pct_change(fill_method=None)
    ms = MarketStructure.from_market("cn.stock")
    bench = ret.mean(axis=1)
    start = score.dropna(how="all").index.min()

    streams: dict[str, pd.Series] = {}
    for frac in (0.05, 0.1, 0.2):
        for hold in (5, 21):
            n = score.notna().sum(axis=1)
            k = (n * frac).clip(lower=1).astype(int)
            w = score.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
            w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
            keep = pd.Series(np.arange(len(w)) % hold == 0, index=w.index)
            w = ms.enforce(w.where(keep, np.nan).ffill().fillna(0.0), close)
            pnl = ((w.shift(1) * ret).sum(axis=1) - w.diff().abs().sum(axis=1) * FEE / 1e4).dropna()
            pnl = pnl[pnl.index >= start]
            streams[f"f{frac}_h{hold}"] = pnl - bench.reindex(pnl.index).fillna(0.0)

    mat = pd.DataFrame(streams).dropna()
    pbo = probability_of_backtest_overfitting(mat, n_splits=16)
    print(
        "configs:",
        {
            k: round(compute_metrics((1 + v).cumprod(), periods_per_year=252).sharpe, 2)
            for k, v in streams.items()
        },
    )
    print("PBO:", pbo)

    champ = streams["f0.1_h21"].dropna()
    blocks = np.array_split(champ, 8)
    sh = [
        compute_metrics((1 + b).cumprod(), periods_per_year=252).sharpe
        for b in blocks
        if len(b) > 60
    ]
    print(f"champion block-Sharpes (8 blocks): {[round(x, 2) for x in sh]}")
    print(
        f"  median {np.median(sh):+.2f} | min {min(sh):+.2f} | frac>0: {np.mean([x > 0 for x in sh]):.0%}"
    )


if __name__ == "__main__":
    main()
