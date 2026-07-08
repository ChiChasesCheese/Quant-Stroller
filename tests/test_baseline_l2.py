"""load_us_stock_panels — the committed offline baseline, now on the L2 clean treatment.

The dashboard + CLI read this fixed curated basket offline; unifying it with the
research L2 seam means it gets the same clean_panel treatment (drop garbage-feed
tickers, NaN impossible ticks) as ohlcv_panels' lake path. A fixed basket has no
index membership, so no PIT mask — like the FX/crypto L2 branch.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.baseline import load_us_stock_panels
from quant.data.storage.csv_store import CsvBarStore


def _seed(root: Path) -> None:
    store = CsvBarStore(root=root)
    idx = pd.date_range("2022-01-03", periods=40, freq="B", tz="UTC")
    for code, px in [("GOOD", 100.0), ("ALSO", 50.0)]:
        vals = px * (1.0 + 0.001 * np.arange(len(idx)))
        store.write_bars(
            Symbol(market="us", kind="stock", code=code),
            "1d",
            pd.DataFrame(
                {
                    "ts": idx,
                    "open": vals,
                    "high": vals * 1.01,
                    "low": vals * 0.99,
                    "close": vals,
                    "volume": 1e6,
                }
            ),
        )
    # JUNK: a garbage feed that repeatedly doubles/halves — clean_panel drops the whole ticker
    junk = np.array([10.0, 10100.0, 9900.0, 12.0, 11000.0] + [50.0] * 35)
    store.write_bars(
        Symbol(market="us", kind="stock", code="JUNK"),
        "1d",
        pd.DataFrame(
            {"ts": idx, "open": junk, "high": junk, "low": junk, "close": junk, "volume": 1e6}
        ),
    )


def test_clean_default_drops_garbage_ticker(tmp_path: Path) -> None:
    _seed(tmp_path)
    panels = load_us_stock_panels(root=tmp_path)  # clean=True by default
    assert "JUNK" not in panels["close"].columns or panels["close"]["JUNK"].isna().all()
    assert {"GOOD", "ALSO"} <= set(panels["close"].columns)


def test_clean_false_preserves_raw_basket(tmp_path: Path) -> None:
    _seed(tmp_path)
    panels = load_us_stock_panels(root=tmp_path, clean=False)
    assert "JUNK" in panels["close"].columns
    assert panels["close"]["JUNK"].notna().any()


def test_clean_keeps_ohlcv_coherent(tmp_path: Path) -> None:
    _seed(tmp_path)
    panels = load_us_stock_panels(root=tmp_path)
    close = panels["close"]
    for field in ("open", "high", "low", "volume"):  # full OHLCV contract
        assert list(panels[field].columns) == list(close.columns)
        assert panels[field].index.equals(close.index)


def test_high_low_panels_present_and_masked_with_close(tmp_path: Path) -> None:
    """ta-style indicators (ATR/ADX/MFI) need high/low — the baseline supplies the full
    OHLCV bundle, with the clean mask applied coherently across every field."""
    _seed(tmp_path)
    panels = load_us_stock_panels(root=tmp_path)

    assert (panels["high"]["GOOD"] >= panels["low"]["GOOD"]).all()
    cell_mask = panels["close"].notna()
    for field in ("high", "low"):
        assert panels[field].notna().equals(cell_mask & panels[field].notna())
