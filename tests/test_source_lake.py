"""LakeSource contract: reads the fornax lake, raises off-host, empty for a missing series."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.sources.lake_src import LakeSource, LakeUnavailableError

_START = datetime(2024, 1, 1, tzinfo=UTC)
_END = datetime(2024, 12, 31, tzinfo=UTC)


def _write_l0(root, exchange: str, code: str, rows: pd.DataFrame) -> None:
    """Write a vendor-verbatim L0 parquet under raw/eodhd/eod/<EX>/<CODE>.parquet."""
    d = root / "raw" / "eodhd" / "eod" / exchange
    d.mkdir(parents=True, exist_ok=True)
    rows.to_parquet(d / f"{code}.parquet", index=False)


def test_reads_lake_when_present(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # L0 keeps raw close AND adjusted_close; LakeSource(adjusted) returns the adjusted close.
    _write_l0(
        tmp_path,
        "US",
        "AAPL",
        pd.DataFrame(
            {
                "date": ["2024-02-26", "2024-02-27"],
                "open": [100.0, 101.0],
                "high": [100.0, 101.0],
                "low": [100.0, 101.0],
                "close": [100.0, 101.0],
                "adjusted_close": [50.0, 50.5],  # half of raw -> scale 0.5
                "volume": [1000, 1100],
            }
        ),
    )
    src = LakeSource(lake_root=str(tmp_path))
    df = src.fetch_bars(Symbol.parse("us.stock.AAPL"), start=_START, end=_END)
    assert list(df.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(df) == 2
    # close := adjusted_close; open rescaled by adjusted/raw (0.5)
    assert df["close"].tolist() == [50.0, 50.5]
    assert df["open"].iloc[0] == pytest.approx(50.0)


def test_raises_off_host_when_lake_absent(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # No US exchange dir under the lake root → we're off fornax → fail loud, do NOT degrade.
    src = LakeSource(lake_root=str(tmp_path))
    with pytest.raises(LakeUnavailableError):
        src.fetch_bars(Symbol.parse("us.stock.AAPL"), start=_START, end=_END)


def test_empty_when_symbol_missing_but_lake_present(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Lake reachable (US dir exists) but this symbol isn't archived → empty, not a raise.
    _write_l0(
        tmp_path,
        "US",
        "MSFT",
        pd.DataFrame(
            {
                "date": ["2024-02-26"],
                "open": [1.0],
                "high": [1.0],
                "low": [1.0],
                "close": [1.0],
                "adjusted_close": [1.0],
                "volume": [1],
            }
        ),
    )
    src = LakeSource(lake_root=str(tmp_path))
    df = src.fetch_bars(Symbol.parse("us.stock.AAPL"), start=_START, end=_END)
    assert df.empty


def test_intraday_rejected(tmp_path) -> None:  # type: ignore[no-untyped-def]
    src = LakeSource(lake_root=str(tmp_path))
    with pytest.raises(ValueError):
        src.fetch_bars(Symbol.parse("us.stock.AAPL"), start=_START, end=_END, timeframe="1m")
