"""Event panel: (close, members) wide tables; the cross-sectional unit is an event, not an asset.

members semantics: on that day the market already has a price and is unresolved (alive window)
AND cumulative volume >= threshold. After death (resolution) close is NaN; **never ffill across
the resolution date**, strategies must close out on the death date, the same discipline as
SP500Universe's "drops out of the index, exit". close in [0,1] is the YES probability."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from quant.data.polymarket.raw import raw_markets, raw_prices


def event_close_panel(
    *,
    min_volume: float = 0.0,
    start: datetime | None = None,
    end: datetime | None = None,
    root: Path | str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Date x slug (close, members) wide tables; members = priced within the alive window AND volume
    above threshold."""
    markets = raw_markets(root)
    markets = markets[markets["volume"].fillna(0) >= min_volume]
    closes: dict[str, pd.Series] = {}
    for _, m in markets.iterrows():
        px = raw_prices(str(m["token_id_yes"]), root)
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
