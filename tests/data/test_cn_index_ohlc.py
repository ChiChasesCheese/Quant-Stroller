"""cn_index_ohlc — OHLC sibling of cn_index_close for session decompositions (qs-e80m)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.data.cn_ashare import cn_index_ohlc


def test_reads_ohlc_drops_padding_and_sorts(tmp_path: Path) -> None:
    d = tmp_path / "index_daily"
    d.mkdir()
    pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-03", "2024-01-02", "2024-01-01"]),
            "open": [3010.0, 3000.0, np.nan],
            "close": [3020.0, 3005.0, np.nan],
            "high": [3030.0, 3010.0, np.nan],
            "low": [3000.0, 2990.0, np.nan],
            "volume": [1.0, 1.0, np.nan],
            "money": [1.0, 1.0, np.nan],
        }
    ).to_parquet(d / "000300.XSHG.parquet")
    df = cn_index_ohlc("000300.XSHG", root=tmp_path)
    assert list(df.columns) == ["ts", "open", "high", "low", "close"]
    assert df["ts"].is_monotonic_increasing and len(df) == 2
    assert df.iloc[0]["open"] == 3000.0 and df.iloc[1]["close"] == 3020.0
    assert cn_index_ohlc("NOPE", root=tmp_path).empty
