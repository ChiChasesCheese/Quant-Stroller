"""L2 事件面板 — (close, members) 宽表,横截面单位是事件不是资产。

members 语义:该日市场已有价格且未结算(存活窗)∧ 累计 volume ≥ 阈值。
死亡(结算)后 close 为 NaN——**绝不 ffill 穿过结算日**,策略必须在死亡日平仓,
与 SP500Universe 的"跌出指数清仓"同一纪律。close ∈ [0,1] 是 YES 概率。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from quant.data.polymarket.lake import lake_markets, lake_prices


def event_close_panel(
    *,
    min_volume: float = 0.0,
    start: datetime | None = None,
    end: datetime | None = None,
    root: Path | str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """日期 x slug 的 (close, members) 宽表;members = 存活窗内有价 ∧ volume 达标。"""
    markets = lake_markets(root)
    markets = markets[markets["volume"].fillna(0) >= min_volume]
    closes: dict[str, pd.Series] = {}
    for _, m in markets.iterrows():
        px = lake_prices(str(m["token_id_yes"]), root)
        if px.empty:
            continue
        s = px.set_index("ts")["price"].resample("1D").last()
        if bool(m["closed"]) and pd.notna(m["end_date"]):
            s = s[s.index <= m["end_date"]]
        closes[str(m["slug"])] = s
    close = pd.DataFrame(closes).sort_index()
    if start is not None:
        close = close[close.index >= pd.Timestamp(start)]
    if end is not None:
        close = close[close.index <= pd.Timestamp(end)]
    members = close.notna()
    return close, members
