"""Committed-baseline panel loader — the shared "no network" entry for CLI + dashboard.

``market_data/`` carries a committed daily us.stock baseline (~89 names, 2004->present) that
every agent inherits from ``main``. This module pivots those CSVs into ``(date x ticker)``
close/open/volume panels so both ``quant factor-report``/``quant experiment`` (CLI) and the
Streamlit dashboard read the exact same offline data through one function.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from quant.core.symbols import Symbol

if TYPE_CHECKING:
    import pandas as pd


def load_us_stock_panels(
    root: Path | str | None = None, timeframe: str = "1d"
) -> dict[str, pd.DataFrame]:
    """Assemble close/open/volume panels from the committed CsvBarStore baseline (no network).

    Reads every ``us/stock/<code>`` series already persisted under ``market_data/`` and pivots
    them into ``(date x ticker)`` panels. Only touches committed CSVs — never fetches.

    Raises:
        FileNotFoundError: when no committed bars exist under the store root.
    """
    import pandas as pd

    from quant.data.storage.csv_store import CsvBarStore

    store = CsvBarStore(root=root)
    stock_dir = Path(store.root) / "us" / "stock"
    closes: dict[str, pd.Series] = {}
    opens: dict[str, pd.Series] = {}
    volumes: dict[str, pd.Series] = {}
    if stock_dir.is_dir():
        for code_dir in sorted(p for p in stock_dir.iterdir() if p.is_dir()):
            sym = Symbol(market="us", kind="stock", code=code_dir.name)
            bars = store.read_bars(sym, timeframe)
            if bars.empty:
                continue
            indexed = bars.set_index("ts")
            closes[code_dir.name] = indexed["close"]
            opens[code_dir.name] = indexed["open"]
            volumes[code_dir.name] = indexed["volume"]
    if not closes:
        raise FileNotFoundError(f"No committed us.stock bars under {stock_dir}")
    close = pd.concat(closes, axis=1).sort_index()
    return {
        "close": close,
        "open": pd.concat(opens, axis=1).sort_index(),
        "volume": pd.concat(volumes, axis=1).reindex_like(close),
    }
