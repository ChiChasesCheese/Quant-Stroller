"""FX/crypto L2 golden: the fixed-basket branch of ohlcv_panels actually cleans.

The US branch has us_ohlcv_panels tests (PIT + clean); this pins that the FX/crypto
branch (_lake_basket_panels via ohlcv_panels) applies the L2 clean treatment too — a
garbage-feed pair is dropped, vwap is the typical price, dtypes are canonical. Without
this the FX/crypto L2 was only shape-tested, not behavior-pinned.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.data.panel import ohlcv_panels

FIELDS = {"open", "high", "low", "close", "volume", "vwap"}


def _lake(tmp_path: Path, exchange: str) -> Path:
    eod = tmp_path / "raw" / "eodhd" / "eod" / exchange
    eod.mkdir(parents=True)
    idx = pd.date_range("2020-01-02", periods=400, freq="B")
    clean = 1.10 + 0.0005 * np.arange(len(idx))
    pd.DataFrame(
        {
            "date": idx.strftime("%Y-%m-%d"),
            "open": clean * 0.999,
            "high": clean * 1.001,
            "low": clean * 0.998,
            "close": clean,
            "adjusted_close": clean,
            "volume": 1e6,
        }
    ).to_parquet(eod / "EURUSD.parquet", index=False)
    # garbage feed: repeated impossible doublings -> clean_panel drops the whole pair
    junk = np.array([1.0, 100.0, 1.0, 100.0, 1.0] + [1.0] * (len(idx) - 5))
    pd.DataFrame(
        {
            "date": idx.strftime("%Y-%m-%d"),
            "open": junk,
            "high": junk,
            "low": junk,
            "close": junk,
            "adjusted_close": junk,
            "volume": 1e6,
        }
    ).to_parquet(eod / "JUNKPAIR.parquet", index=False)
    return tmp_path


def test_fx_basket_l2_cleans_and_shapes(tmp_path: Path) -> None:
    root = _lake(tmp_path, "FOREX")
    panels = ohlcv_panels(
        "fx.spot",
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2021, 6, 30, tzinfo=UTC),
        lake_root=root,
        codes=["EURUSD", "JUNKPAIR"],
    )
    assert set(panels) == FIELDS
    cols = set(panels["close"].columns)
    assert "EURUSD" in cols
    assert "JUNKPAIR" not in cols  # L2 clean dropped the garbage feed
    assert str(panels["close"].index.tz) == "UTC"


def test_fx_basket_vwap_is_typical_price(tmp_path: Path) -> None:
    root = _lake(tmp_path, "FOREX")
    panels = ohlcv_panels(
        "fx.spot",
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2021, 6, 30, tzinfo=UTC),
        lake_root=root,
        codes=["EURUSD"],
    )
    expected = (panels["high"] + panels["low"] + panels["close"]) / 3.0
    pd.testing.assert_frame_equal(panels["vwap"], expected)


def test_crypto_basket_empty_lake_is_graceful(tmp_path: Path) -> None:
    (tmp_path / "raw" / "eodhd" / "eod" / "CC").mkdir(parents=True)
    panels = ohlcv_panels(
        "crypto.spot",
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2021, 1, 1, tzinfo=UTC),
        lake_root=tmp_path,
        codes=["BTC-USD"],
    )
    assert set(panels) == FIELDS
    assert panels["close"].empty
