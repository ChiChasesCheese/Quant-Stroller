"""OpenBBSource implements DataSource via an injectable fetch seam (zero network)."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.openbb.source import OpenBBSource


def _fake_fetch(**_kwargs: object) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03"],
            "open": [1.0, 2.0],
            "high": [1.5, 2.5],
            "low": [0.9, 1.8],
            "close": [1.1, 2.2],
            "volume": [100, 200],
        }
    )


def test_fetch_bars_returns_datasource_contract() -> None:
    src = OpenBBSource(provider="yfinance", fetch_fn=_fake_fetch)
    out = src.fetch_bars(
        Symbol.parse("us.stock.AAPL"),
        datetime(2024, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 10, tzinfo=UTC),
    )
    assert list(out.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert len(out) == 2
    assert out["close"].iloc[-1] == 2.2


def test_fetch_bars_without_fetch_fn_requires_openbb_package() -> None:
    src = OpenBBSource(provider="yfinance")
    with pytest.raises(Exception) as ei:
        src.fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 10, tzinfo=UTC),
        )
    # Either unavailable (no extra) or a downstream provider error — never silent empty.
    assert ei.value is not None
