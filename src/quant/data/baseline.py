"""Baseline panel loader — the shared "no network once provisioned" entry point.

The bars baseline (the S&P 500 survivorship-free PIT universe, ~1200 us.stock names
incl. delisted, defined by ``config/baseline_universe.yaml``) lives in the gitignored
vendor cache filled by
``quant.data.provision.ensure_remote_baseline`` (EODHD, total-return close). This module
pivots those CSVs into ``(date x ticker)`` close/open/volume panels so ``quant
factor-report``/``quant experiment`` (CLI), the web reports and the Streamlit dashboard
all read the exact same local data through one function.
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
    """Assemble full OHLCV panels from the local CsvBarStore baseline cache (no network).

    Reads every ``us/stock/<code>`` series already persisted under the resolved baseline
    root and pivots them into ``(date x ticker)`` panels. Never fetches — provision first
    via ``quant.data.provision.ensure_remote_baseline`` (needs ``EODHD_API_KEY``).

    ``clean=True`` (default) applies the same L2 treatment as the lake-backed
    :func:`quant.data.panel.ohlcv_panels` — :func:`quant.data.artifacts.clean_panel` drops
    garbage-feed tickers and NaNs impossible ticks, coherently across O/H/L/V — so the
    dashboard/CLI baseline is L2-consistent with the research path. This returns the
    full pivoted panel (every provisioned name, all its history) — it does NOT apply the
    date-varying index-membership mask; survivorship-correct cross-sectional work uses
    :func:`quant.data.universe.sp500_close_panel`, which PIT-masks the same names.
    ``clean=False`` returns the raw pivoted basket.

    Raises:
        FileNotFoundError: when no bars exist under the store root (unprovisioned cache).
    """
    import pandas as pd

    from quant.data.storage.csv_store import CsvBarStore

    # root=None -> the gitignored vendor cache (quant.data.provision seam).
    store = CsvBarStore(root=root)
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
