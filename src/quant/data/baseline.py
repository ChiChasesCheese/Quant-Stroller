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
    root: Path | str | None = None, timeframe: str = "1d", *, clean: bool = True
) -> dict[str, pd.DataFrame]:
    """Assemble full OHLCV panels from the committed CsvBarStore baseline (no network).

    Reads every ``us/stock/<code>`` series already persisted under ``market_data/`` and pivots
    them into ``(date x ticker)`` panels. Only touches committed CSVs — never fetches.

    ``clean=True`` (default) applies the same L2 treatment as the lake-backed
    :func:`quant.data.panel.ohlcv_panels` — :func:`quant.data.artifacts.clean_panel` drops
    garbage-feed tickers and NaNs impossible ticks, coherently across O/H/L/V — so the
    offline dashboard/CLI baseline is L2-consistent with the research path. The committed
    baseline is a fixed curated basket (no index membership), so there is no PIT mask, like
    the FX/crypto L2 branch. ``clean=False`` returns the raw pivoted basket.

    Raises:
        FileNotFoundError: when no committed bars exist under the store root.
    """
    import pandas as pd

    from quant.data.provision import resolve_baseline_root
    from quant.data.storage.csv_store import CsvBarStore

    # root=None resolves through the provisioning seam: committed market_data/ by
    # default, the remote-filled cache under QUANT_DATA_MODE=remote — one env flip
    # migrates every consumer (CLI / web / dashboard / marked tests) at once.
    store = CsvBarStore(root=root if root is not None else resolve_baseline_root())
    stock_dir = Path(store.root) / "us" / "stock"
    fields = ("open", "high", "low", "close", "volume")
    series: dict[str, dict[str, pd.Series]] = {f: {} for f in fields}
    if stock_dir.is_dir():
        for code_dir in sorted(p for p in stock_dir.iterdir() if p.is_dir()):
            sym = Symbol(market="us", kind="stock", code=code_dir.name)
            bars = store.read_bars(sym, timeframe)
            if bars.empty:
                continue
            indexed = bars.set_index("ts")
            for f in fields:
                series[f][code_dir.name] = indexed[f]
    if not series["close"]:
        raise FileNotFoundError(f"No committed us.stock bars under {stock_dir}")
    close = pd.concat(series["close"], axis=1).sort_index()
    panels = {"close": close} | {
        f: pd.concat(series[f], axis=1).sort_index().reindex_like(close)
        for f in fields
        if f != "close"
    }
    if not clean:
        return panels
    from quant.data.artifacts import clean_panel

    cleaned, _n, dropped = clean_panel(close)
    keep = [c for c in cleaned.columns if c not in set(dropped)]
    cleaned = cleaned[keep]
    cell = cleaned.notna()
    out = {f: panels[f][keep].where(cell) for f in fields if f != "close"}
    out["close"] = cleaned
    return out
