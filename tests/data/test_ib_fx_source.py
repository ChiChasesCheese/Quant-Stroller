"""``IbForexSource`` — the DataSource face over the IB forex raw zone (mirrors the
``NpzMatrixSource`` test shape: tmp fixture in the vendor layout, then the seven contract
checks; vendor handling itself is covered in ``test_raw_ib.py``)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.sources.ib_fx_source import IbForexSource

_START = datetime(2024, 1, 1, tzinfo=UTC)
_END = datetime(2024, 2, 1, tzinfo=UTC)


def _write(root: Path, pair: str, timeframe: str, field: str, ts: pd.DatetimeIndex) -> None:
    d = root / "raw" / "ib" / "forex" / pair / timeframe
    d.mkdir(parents=True, exist_ok=True)
    n = len(ts)
    pd.DataFrame(
        {
            "date": ["x"] * n,  # vendor-verbatim column, reader must not depend on it
            "open": [1.0] * n,
            "high": [1.2] * n,
            "low": [0.9] * n,
            "close": [1.1] * n,
            "volume": [-1.0] * n,
            "ts": ts,
        }
    ).to_parquet(d / f"{field}.parquet", index=False)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    days = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"], utc=True)
    _write(tmp_path, "EURUSD", "1d", "MIDPOINT", days)
    _write(tmp_path, "EURUSD", "1d", "BID", days)
    _write(tmp_path, "EURUSD", "1h", "MIDPOINT", pd.to_datetime(["2024-01-02 14:00"], utc=True))
    return tmp_path


def test_contract(root: Path) -> None:
    df = IbForexSource(root).fetch_bars(Symbol.parse("fx.spot.EURUSD"), _START, _END)
    assert list(df.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert str(df["ts"].dt.tz) == "UTC"
    assert df["ts"].is_monotonic_increasing and df["ts"].is_unique
    assert len(df) == 3
    assert df["volume"].dtype == "float64" and (df["volume"] == 0.0).all()
    assert isinstance(df.index, pd.RangeIndex)


def test_window_and_field(root: Path) -> None:
    df = IbForexSource(root).fetch_bars(
        Symbol.parse("fx.spot.EURUSD"), datetime(2024, 1, 3, tzinfo=UTC), _END
    )
    assert len(df) == 2
    assert (
        not IbForexSource(root, field="BID")
        .fetch_bars(Symbol.parse("fx.spot.EURUSD"), _START, _END)
        .empty
    )
    assert (
        IbForexSource(root, field="ASK")
        .fetch_bars(Symbol.parse("fx.spot.EURUSD"), _START, _END)
        .empty
    )


def test_hourly_close_label(root: Path) -> None:
    """Vendor start-label 14:00 comes out as the 15:00 bar close (repo ts convention)."""
    df = IbForexSource(root).fetch_bars(
        Symbol.parse("fx.spot.EURUSD"), _START, _END, timeframe="1h"
    )
    assert list(df["ts"]) == [pd.Timestamp("2024-01-02 15:00", tz="UTC")]


def test_missing_symbol_is_empty_not_raise(root: Path) -> None:
    df = IbForexSource(root).fetch_bars(Symbol.parse("fx.spot.GBPUSD"), _START, _END)
    assert df.empty and list(df.columns) == ["ts", "open", "high", "low", "close", "volume"]


def test_rejections(root: Path) -> None:
    src = IbForexSource(root)
    with pytest.raises(ValueError, match="supports"):
        src.fetch_bars(Symbol.parse("fx.spot.EURUSD"), _START, _END, timeframe="5m")
    with pytest.raises(ValueError, match="fx"):
        src.fetch_bars(Symbol.parse("us.stock.AAPL"), _START, _END)
    assert src.supports(Symbol.parse("fx.spot.USDJPY"))
    assert not src.supports(Symbol.parse("crypto.spot.BTC/USDT"))
