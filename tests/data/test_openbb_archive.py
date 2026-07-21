"""raw/openbb archive layout + manifest."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.data.openbb.archive import archive_frame, openbb_raw_root
from quant.data.openbb.source import OPENBB_YF_5M_DATASET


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


def test_archive_yfinance_5m_dataset_path(tmp_path: Path) -> None:
    """Promoted 5m axis lands under raw/openbb/yfinance/equity_5m/ (qs-oie)."""
    df = pd.DataFrame(
        {
            "ts": pd.to_datetime(
                ["2026-07-18T14:30:00Z", "2026-07-18T14:35:00Z"],
                utc=True,
            ),
            "open": [500.0, 500.5],
            "high": [501.0, 501.5],
            "low": [499.0, 500.0],
            "close": [500.5, 501.0],
            "volume": [1000.0, 1100.0],
        }
    )
    path = archive_frame(
        df,
        root=tmp_path,
        provider="yfinance",
        dataset=OPENBB_YF_5M_DATASET,
        key="SPY",
    )
    assert OPENBB_YF_5M_DATASET == "equity_5m"
    assert path == openbb_raw_root(tmp_path) / "yfinance" / "equity_5m" / "SPY.parquet"
    assert path.exists()
