"""Pure OBBject/DataFrame → bars contract (no network, no openbb package)."""

from __future__ import annotations

import pandas as pd
import pytest

from quant.data.openbb.to_bars import to_bars


def test_to_bars_normalizes_ohlcv_utc_sorted() -> None:
    raw = pd.DataFrame(
        {
            "date": ["2024-01-03", "2024-01-02"],
            "open": [2.0, 1.0],
            "high": [2.5, 1.5],
            "low": [1.8, 0.9],
            "close": [2.2, 1.1],
            "volume": [200, 100],
        }
    )
    out = to_bars(raw)
    assert list(out.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert str(out["ts"].dt.tz) == "UTC"
    assert out["ts"].is_monotonic_increasing
    assert out["close"].tolist() == [1.1, 2.2]
    assert out["volume"].tolist() == [100, 200]


def test_to_bars_empty_returns_schema() -> None:
    out = to_bars(pd.DataFrame())
    assert list(out.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert out.empty


def test_to_bars_rejects_missing_close() -> None:
    raw = pd.DataFrame({"date": ["2024-01-02"], "open": [1.0]})
    with pytest.raises(ValueError, match="close"):
        to_bars(raw)
