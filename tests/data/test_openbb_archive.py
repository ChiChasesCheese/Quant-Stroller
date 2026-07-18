"""raw/openbb archive layout + manifest."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.data.openbb.archive import archive_frame, openbb_raw_root


def test_archive_frame_writes_parquet_and_manifest(tmp_path: Path) -> None:
    df = pd.DataFrame(
        {
            "ts": pd.to_datetime(["2024-01-02", "2024-01-03"], utc=True),
            "close": [1.0, 2.0],
        }
    )
    path = archive_frame(
        df,
        root=tmp_path,
        provider="yfinance",
        dataset="equity_hist",
        key="AAPL",
    )
    assert path.exists()
    assert path == openbb_raw_root(tmp_path) / "yfinance" / "equity_hist" / "AAPL.parquet"
    manifest = openbb_raw_root(tmp_path) / "_state" / "manifest.jsonl"
    assert manifest.exists()
    lines = manifest.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    assert "yfinance" in lines[0]
