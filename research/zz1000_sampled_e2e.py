"""Sampled e2e gate: run top-ADV zz1000 holdings' monthly signal through NautilusEngine.

The portfolio-level e2e is a framework gap (Nautilus is single-symbol), so this validates the
COST/FILL assumption on representative names: for each of the K highest-dollar-volume names the
sleeve actually held, replay its monthly enter/exit signal through real matching and compare
the realized per-name equity vs the vectorized assumption (close-fill minus 20bps).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.nautilus_engine import NautilusEngine
from quant.data.cn_ashare import cn_ohlcv_panels
from quant.strategy.base import Signal, Strategy

HOLD, FRAC, K = 21, 0.1, 3


class _Replay(Strategy):
    name = "zz_replay"

    def __init__(self, entries: pd.Series, exits: pd.Series) -> None:
        self._e, self._x = entries, exits

    def signals(self, bars: pd.DataFrame) -> Signal:
        idx = bars.index
        raw = bars["ts"] if "ts" in bars.columns else bars.index
        ts = pd.DatetimeIndex(raw)
        ts = ts.tz_localize(None) if ts.tz is not None else ts
        e = pd.Series(self._e.reindex(ts).fillna(False).to_numpy(), index=idx)
        x = pd.Series(self._x.reindex(ts).fillna(False).to_numpy(), index=idx)
        return Signal(long_entries=e, long_exits=x)


def main() -> None:
    score = pd.read_parquet(Path("research/data_cache") / "cn_zoo_score_zz1000.parquet")
    score.index = pd.DatetimeIndex(score.index).tz_localize(None)
    b = cn_ohlcv_panels("zz1000")
    close, vol = b["close"], b["volume"]
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    vol.index = close.index
    score = score.reindex(index=close.index, columns=close.columns).where(close.notna())
    n = score.notna().sum(axis=1)
    k = (n * FRAC).clip(lower=1).astype(int)
    member = score.rank(axis=1, ascending=False).le(k, axis=0)
    keep = pd.Series(np.arange(len(member)) % HOLD == 0, index=member.index)
    held = member.where(keep).ffill().fillna(False).astype(bool)
    adv = (close * vol).where(held).median()
    picks = adv.sort_values(ascending=False).head(K).index.tolist()
    print("sampled names (top ADV among holdings):", picks)

    for code in picks:
        h = held[code]
        entries = h & ~h.shift(1, fill_value=False)
        exits = ~h & h.shift(1, fill_value=False)
        px = close[code].dropna()
        bars = pd.DataFrame(
            {
                "ts": pd.DatetimeIndex(px.index).tz_localize("UTC"),
                "open": px,
                "high": px,
                "low": px,
                "close": px,
                "volume": vol[code].reindex(px.index).fillna(0.0),
            }
        ).reset_index(drop=True)
        # vectorized assumption: close-fill, 20bps per side
        r = px.pct_change(fill_method=None)
        vec = (h.reindex(px.index).fillna(False).shift(1).fillna(False) * r) - (
            entries | exits
        ).reindex(px.index).fillna(False).astype(float) * 20 / 1e4
        vec_eq = float((1 + vec.fillna(0.0)).prod())
        res = NautilusEngine(commission_bps=20.0).run(
            bars, _Replay(entries, exits), symbol=f"cn.stock.{code}"
        )
        naut_eq = float(res.equity.iloc[-1] / res.equity.iloc[0])
        print(
            f"  {code}: vectorized {vec_eq:.3f}x vs nautilus {naut_eq:.3f}x  "
            f"(gap {100 * (naut_eq / vec_eq - 1):+.1f}%)"
        )


if __name__ == "__main__":
    main()
