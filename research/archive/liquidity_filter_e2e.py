"""Liquidity filter on a real equity universe — keep cross-sectional alpha tradeable.

Demonstrates the VolumePairList analog: compute rolling average dollar volume on the
committed equity panel, mask names below an institutional ADV floor, and show the effect on
a cross-sectional reversal signal. The point: a filtered universe holds only names you could
actually trade at size, so the backtested edge isn't an illiquid-microcap mirage.

    uv run python research/liquidity_filter_e2e.py
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.liquidity import apply_liquidity_filter, dollar_volume, liquidity_mask
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore


def _reversal_sharpe(close: pd.DataFrame) -> float:
    # simple 5-day cross-sectional reversal: short recent winners, long recent losers
    score = -(close / close.shift(5) - 1.0)
    k = max(1, close.shape[1] // 5)
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    ret = ((top / k - bot / k).shift(1) * close.pct_change(fill_method=None)).sum(axis=1).dropna()
    return float(ret.mean() / ret.std() * np.sqrt(252)) if ret.std() > 0 else 0.0


def main() -> None:
    store = CsvBarStore(root=resolve_baseline_root())
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    close, volume = {}, {}
    for t in names:
        df = store.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            close[t] = df.set_index("ts")["close"]
            volume[t] = df.set_index("ts")["volume"]
    c = pd.DataFrame(close).sort_index()
    v = pd.DataFrame(volume).sort_index()

    adv = dollar_volume(c, v).rolling(63).mean().iloc[-1].dropna().sort_values()
    print(f"universe: {c.shape[1]} names. Recent 63d ADV ($M):")
    print("  thinnest: " + ", ".join(f"{n} {x / 1e6:.0f}" for n, x in adv.head(4).items()))
    print("  deepest:  " + ", ".join(f"{n} {x / 1e6:.0f}" for n, x in adv.tail(4).items()))

    print(f"\n{'$ADV floor':>12}{'tradeable':>11}{'reversal Sharpe':>17}")
    print(f"{'none':>12}{c.shape[1]:>11}{_reversal_sharpe(c):>17.2f}")
    for floor in (50e6, 200e6, 1e9):
        mask = liquidity_mask(c, v, min_dollar_volume=floor, window=63)
        tradeable = int(mask.tail(252).sum(axis=1).median())  # typical breadth over last year
        cf = apply_liquidity_filter(c, mask)
        print(f"{f'${floor / 1e6:.0f}M':>12}{tradeable:>11}{_reversal_sharpe(cf):>17.2f}")
    print("\n  Tighter floors shrink the universe to names tradeable at size; if the edge")
    print("  survives the filter it's real, if it evaporates it lived in illiquid names.")


if __name__ == "__main__":
    main()
